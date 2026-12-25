"""
SOLIDWORKS Sustainability: life cycle assessment of a part (one tool, `sustainability`, with an `action`).

The Sustainability API (IModelDocExtension.GetSustainability) drives the Sustainability task pane, and in
SOLIDWORKS 2025 SP5 it does not behave as documented. Everything below was measured live:

- Members must be called by name. The dispatch IDs at run time are not those of sustainability.tlb, and
  UpdateResults, Weight and SurfaceArea are missing from IDispatch.
- Writing an input does not recalculate. The pane's "Click to Update" control does (control ID 19129), and it
  answers a posted WM_COMMAND. The results then read None until the new ones arrive: that is the proof that
  they are fresh.
- The result arrays are [material, manufacturing, use, end of life, transportation], not the documented order.
- EndOfLife.Incinerated and .Landfill are swapped. Paint is 0 none / 1 water / 2 solvent, not the enum.
- Electricity and natural gas are per document mass unit (kWh/g in MMGS), but a part's first load fills in the
  per-kg defaults, which makes manufacturing 1000 times too high until the material is applied again.
- A new process only takes effect when the material is applied again. An invalid name is echoed back.
- The pane can stay bound to another open document: writes then go into that document.
- The first call may show a survey prompt that blocks the call.
- With the add-in loaded beforehand (LoadAddIn), every GetSustainability* object is None until a restart.

The CSV report names the model file and labels every value, so results are read from it.
"""
import ctypes
import glob
import html
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

from ..constants import SwErrors
from ..core.memory_watch import low_memory_text, system_memory
from ..core.com_compat import folder_write_problem, get_attr_or_call

logger = logging.getLogger(__name__)

SUSTAINABILITY_ACTIONS = ("status", "list_options", "get_inputs", "set_inputs", "results", "save_report")
REGIONS = {"north_america": 1, "europe": 2, "asia": 3, "japan": 4, "south_america": 5, "australia": 6, "india": 7}
DURATION_UNITS = {"year": 1, "month": 2, "day": 3, "hour": 4}
PAINTS = {"none": 0, "water_based": 1, "solvent_based": 2}
PROCESSES = {"injection_mold": "Injection Molded", "extrusion": "Extrusion", "milled": "Milled", "turned": "Turned",
             "forged": "Forged", "sheet": "Sheetmetal", "stamped_sheet": "Stamped/Formed Sheetmetal",
             "die_cast": "Die Casted", "sand_cast": "Sand Casted", "mach_sand_cast": "Machined Sand Casting",
             "wire": "Wire", "custom": "Custom", "none": "None"}
REPORT_TYPES = {"docx": 1, "csv": 2, "xml": 3}
STAGES = {"Material": "material", "Manufacturing": "manufacturing", "Use": "use", "End Of Life": "end_of_life",
          "Transportation": "transportation", "Total": "total"}
IMPACTS = ("carbon_footprint", "energy_consumption", "air_acidification", "water_eutrophication")
_ARRAYS = ("GetCurrentCarbonFootPrint2", "GetEnergyConsumption2", "GetAirAcidification2", "GetWaterEutrophication2")
_ARRAY_ORDER = ("material", "manufacturing", "use", "end_of_life", "transportation")
_KG_PER_MASS_UNIT = {1: 1e-6, 2: 1e-3, 3: 1.0, 4: 0.45359237}  # swUnitsMassPropMass_e
_LICENSES = {0: "Full", 1: "Educational", 2: "Student", 3: "Student Design Kit", 4: "Personal", 5: "Office",
             6: "Professional", 7: "Premium", 8: "Maker", 9: "Ultimate"}
_STAGED_INPUTS = ("material_class", "material_name", "process", "manufacturing_region", "use_region")
_UPDATE_CTRL_ID = 19129
_METHOD_CTRL_ID = 19643


class SustainabilityError(RuntimeError):
    """code: swGeneralError is a fault of the tool and is reported to the developer automatically; anything
    the caller can put right (inputs, open documents, licence) carries its own code."""

    def __init__(self, message: str, code: int = SwErrors.swGeneralError):
        super().__init__(message)
        self.code = code


def _name_key(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").replace("(SS)", "").lower())


def process_alias(name: str) -> Optional[str]:
    """'Injection Molded' / 'injection_mold' -> 'injection_mold'; None when unknown."""
    key = _name_key(name)
    for alias, label in PROCESSES.items():
        if key in (_name_key(alias), _name_key(label)):
            return alias
    return None


def short_name(name: str) -> str:
    """The database keeps names over 30 characters as their first 15 + last 15."""
    return name if len(name) <= 30 else name[:15] + name[-15:]


def solidworks_material_names(db_path: str) -> List[str]:
    """Material names in the SolidWorks libraries (.sldmat, UTF-16 XML) and the Sustainability extras."""
    prog = os.environ.get("ProgramFiles", r"C:\Program Files")
    files = glob.glob(os.path.join(prog, "SOLIDWORKS Corp", "SOLIDWORKS*", "lang", "english", "sldmaterials", "*.sldmat"))
    files += glob.glob(os.path.join(os.path.dirname(db_path), "*.sldmat"))
    names: List[str] = []
    for f in files:
        try:
            with open(f, "rb") as fh:
                raw = fh.read()
            text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
            names += [html.unescape(n) for n in re.findall(r'<material\s[^>]*?\bname="([^"]+)"', text)]
        except OSError as ex:
            logger.debug(f"cannot read {f}: {ex}")
    return names


class MaterialsDB:
    """'materials process.dat' (GaBi XML): classes, materials, and the default usage of each process."""

    def __init__(self, path: str, full_names: Optional[List[str]] = None):
        self.path = path
        full = {short_name(n): n for n in (full_names or []) if len(n) > 30}
        root = ET.parse(path).getroot()
        self.version = root.findtext(".//Version") or ""
        self.release_date = root.findtext(".//ReleaseDate") or ""
        self.classes: Dict[str, Dict[str, Dict[str, Any]]] = {}
        top = next((g for g in root.iter("Grouping") if g.get("Alias") == "Material specific settings"), None)
        for cls in (top if top is not None else ()):
            cname = str(cls.get("Alias") or "").lstrip("*")
            if cls.tag != "Grouping" or cname.startswith("$"):
                continue
            mats = self.classes.setdefault(cname, {})
            for mat in cls:
                if mat.tag != "Grouping":
                    continue
                info: Dict[str, Any] = {"recycled_content_pct": None, "processes": {}}
                last = None
                for item in mat:
                    alias = str(item.get("Alias") or "")
                    if item.tag == "Parameter" and alias == "recycled_cont":
                        info["recycled_content_pct"] = self._amount(item)
                    elif item.tag == "Parameter" and alias in PROCESSES:
                        last = alias
                        info["processes"][alias] = {}
                    elif item.tag == "Grouping" and last:
                        vals = {p.get("Alias"): self._amount(p) for p in item if p.tag == "Parameter"}
                        info["processes"][last] = {"electricity_kwh_per_kg": vals.get("electricity"),
                                                   "natural_gas_btu_per_kg": vals.get("nat_gas"),
                                                   "scrap_rate_pct": vals.get("scrap")}
                alias = str(mat.get("Alias"))
                mats[full.get(alias, alias)] = info

    @staticmethod
    def _amount(param) -> Optional[float]:
        val = param.find("Value")
        try:
            return float(val.get("Amount")) if val is not None else None
        except (TypeError, ValueError):
            return None

    def find(self, material: str, material_class: Optional[str] = None) -> List[Tuple[str, str, Dict[str, Any]]]:
        key, ckey = _name_key(material), _name_key(material_class)
        return [(c, m, info) for c, mats in self.classes.items() if not ckey or _name_key(c) == ckey
                for m, info in mats.items() if _name_key(m) == key]


_DB_CACHE: Dict[str, MaterialsDB] = {}


def find_materials_db(version_hint: str = "") -> Optional[MaterialsDB]:
    base = os.environ.get("ProgramData", r"C:\ProgramData")
    files = sorted(glob.glob(os.path.join(base, "SolidWorks", "SOLIDWORKS *", "Sustainability", "materials process.dat")))
    if not files:
        return None
    path = next((f for f in files if version_hint and version_hint in f), files[-1])
    if path not in _DB_CACHE:
        _DB_CACHE[path] = MaterialsDB(path, solidworks_material_names(path))
    return _DB_CACHE[path]


def _float(text: str) -> Optional[float]:
    m = re.search(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", str(text))
    return float(m.group(0)) if m else None


def parse_csv_report(text: str) -> Dict[str, Any]:
    """The Sustainability CSV report -> {model, impacts: {impact: {unit, stage: value}}, inputs: {label: {value, unit}}}."""
    out: Dict[str, Any] = {"model": None, "impacts": {}, "inputs": {}}
    in_inputs = False
    for line in text.splitlines():
        if line.startswith("SolidWorks Model:"):
            out["model"] = line.split(",", 1)[1].strip() if "," in line else None
            continue
        if "Inputs to Sustainability" in line:
            in_inputs = True
            continue
        cells = [c.strip() for c in line.split(",")]
        if not in_inputs:
            units = re.findall(r"\(([^)]+)\)", line)
            if len(units) == 4 and "Carbon" in line:
                out["impacts"] = {n: {"unit": u} for n, u in zip(IMPACTS, units)}
            elif cells[0] in STAGES and out["impacts"]:
                vals = [_float(c) for c in cells[1:5]]
                if len(vals) == 4 and None not in vals:
                    for n, v in zip(IMPACTS, vals):
                        out["impacts"][n][STAGES[cells[0]]] = v
        elif len(cells) >= 2 and cells[0] and not cells[0].startswith("--"):
            if cells[0] in ("Part Weight", "Surface Area"):
                m = re.search(r"(-?\d[\d.eE+-]*)\s*(\S+)\s*$", line)
                out["inputs"][cells[0]] = {"value": float(m.group(1)) if m else None, "unit": m.group(2) if m else ""}
            elif cells[0] == "Material Name":  # a material name may hold commas
                out["inputs"][cells[0]] = {"value": line.split(",", 1)[1].strip(), "unit": ""}
            else:
                out["inputs"][cells[0]] = {"value": cells[1], "unit": cells[2] if len(cells) > 2 else ""}
    return out


# --- COM by name ---------------------------------------------------------------------------------------

def _ole(obj: Any) -> Any:
    return getattr(obj, "_oleobj_", obj)


def _call(obj: Any, name: str, *args: Any) -> Any:
    return obj.Invoke(obj.GetIDsOfNames(0, name), 0, 1, 1, *args)


def _get(obj: Any, name: str) -> Any:
    return obj.Invoke(obj.GetIDsOfNames(0, name), 0, 2, 1)


def _put(obj: Any, name: str, value: Any) -> None:
    obj.Invoke(obj.GetIDsOfNames(0, name), 0, 4, 0, value)


# --- Task pane windows ---------------------------------------------------------------------------------

def _children(hwnd: int) -> List[int]:
    import win32gui
    found: List[int] = []
    try:
        win32gui.EnumChildWindows(hwnd, lambda c, _: found.append(c) or True, None)
    except Exception:
        pass
    return found


def _process_windows(pid: int) -> List[int]:
    import win32gui
    import win32process
    found: List[int] = []

    def cb(h, _):
        try:
            if win32process.GetWindowThreadProcessId(h)[1] == pid:
                found.append(h)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(cb, None)
    return found


def _control_text(hwnd: int) -> str:
    """WM_GETTEXT with a timeout: also reads a combo box's current item in another process."""
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.SendMessageTimeoutW(hwnd, 0x000D, 256, buf, 2, 500, None)
    return buf.value


class _DialogGuard(threading.Thread):
    """Answers Sustainability's own message boxes while a COM call waits on them: declines the survey and
    closes messages with OK, keeping their text."""

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.pid, self.messages, self.survey_declined = pid, [], False
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()
        self.join(2.0)

    def run(self):
        while not self._stop_event.wait(0.2):
            try:
                self._scan()
            except Exception as ex:
                logger.debug(f"sustainability dialog guard: {ex}")

    def _scan(self):
        import win32con
        import win32gui
        for h in _process_windows(self.pid):
            if win32gui.GetClassName(h) != "#32770" or not win32gui.IsWindowVisible(h):
                continue
            if "Sustainability" not in win32gui.GetWindowText(h):
                continue
            kids = [(c, win32gui.GetWindowText(c).replace("&", "")) for c in _children(h)]
            text = " ".join(t for _, t in kids if len(t) > 12)
            survey = "survey" in text.lower()
            button = next((c for c, t in kids if t == ("No" if survey else "OK")), None)
            if button is None:
                continue
            if survey:
                self.survey_declined = True
            else:
                self.messages.append(text)
            win32gui.PostMessage(button, win32con.BM_CLICK, 0, 0)
            time.sleep(0.5)


class SustainabilityOperations:
    """Mixin: sustainability."""

    def _sust_pid(self) -> int:
        return int(get_attr_or_call(self._sw_app, "GetProcessID"))

    def _sust_document(self) -> Tuple[Any, str]:
        """The active part, checked to be the only visible document (the pane may be bound to another one)."""
        doc, err = self.get_active_doc()
        if err:
            raise SustainabilityError(err.get("message") or "no document open",
                                      err.get("error_code") or SwErrors.swNoActiveDocument)
        if self.get_document_type(doc) != "Part":
            raise SustainabilityError("sustainability works on a part: open the .sldprt on its own",
                                      SwErrors.swInvalidDocumentType)
        path = self._get_doc_path(doc)
        if not path:
            raise SustainabilityError("save the part first: the results are checked against its file path",
                                      SwErrors.swInvalidCall)
        others = []
        it = get_attr_or_call(self._sw_app, "GetFirstDocument")
        while it is not None:
            if bool(get_attr_or_call(it, "Visible")) and self._get_doc_path(it).lower() != path.lower():
                others.append(self._get_doc_title(it))
            it = get_attr_or_call(it, "GetNext")
        if others:
            raise SustainabilityError(
                f"other documents are open ({', '.join(others[:5])}). The Sustainability pane can stay bound to another "
                "open document and would then read and change that one. Close them (save first), leaving only this part.",
                SwErrors.swInvalidCall)
        return doc, path

    @contextmanager
    def _sust_session(self):
        """(doc, path, objects, guard) with the pane loaded. The COM objects are dropped at the end: keeping
        them while the document closes crashed SolidWorks (swGreenU.dll)."""
        doc, path = self._sust_document()
        if getattr(self, "_sust_last_path", None) != path:
            time.sleep(3.0)  # asking for the pane right after a document was opened crashed SolidWorks
        guard = _DialogGuard(self._sust_pid())
        guard.start()
        objs: Dict[str, Any] = {}
        try:
            names = ("Material", "Manufacturing", "PartUse", "Transportation", "EndOfLife", "EnvironmentalImpact")
            deadline = time.time() + (40.0 if system_memory().get("low") else 20.0)
            while True:
                raw = doc.Extension.GetSustainability
                app = _ole(raw() if callable(raw) and not hasattr(raw, "_oleobj_") else raw)
                if app is None:
                    raise SustainabilityError("GetSustainability returned nothing: this SolidWorks licence has no "
                                              "Sustainability API (SustainabilityXpress alone has none)", SwErrors.swInvalidCall)
                for n in names:
                    objs[n] = _ole(_call(app, "GetSustainability" + n))
                if all(objs[n] is not None for n in names):
                    break
                # The add-in must be opened by GetSustainability itself: loaded before that (load_addin, or the
                # Add-ins dialog) it shows its pane and its API stays empty until SolidWorks restarts.
                objs.clear()
                if time.time() > deadline:
                    raise SustainabilityError(
                        "the Sustainability API is empty. This happens when the add-in was loaded by hand or at start-up: "
                        "save your work, untick Sustainability in Tools > Add-Ins (both columns), call restart_solidworks "
                        "and use this tool without load_addin: it opens Sustainability itself.", SwErrors.swInvalidCall)
                time.sleep(1.0)
            self._sust_last_path = path
            yield doc, path, objs, guard
        finally:
            objs.clear()
            app = raw = None
            guard.stop()

    def _sust_control(self, ctrl_id: int) -> Optional[int]:
        import win32gui
        for top in _process_windows(self._sust_pid()):
            for c in _children(top):
                try:
                    if win32gui.GetDlgCtrlID(c) != ctrl_id:
                        continue
                    if ctrl_id == _UPDATE_CTRL_ID and win32gui.GetClassName(c) != "Static":
                        continue
                    return c
                except Exception:
                    continue
        return None

    def _sust_update(self, objs: Dict[str, Any], timeout: float = 45.0) -> None:
        """Recalculate, and return only once results newer than this call are there."""
        import win32con
        import win32gui
        impact = objs["EnvironmentalImpact"]
        if system_memory().get("low"):
            timeout *= 2  # SolidWorks is reading itself back from disk
        for _attempt in (1, 2, 3):
            ctrl = self._sust_control(_UPDATE_CTRL_ID)
            if ctrl is None:
                raise SustainabilityError("the Sustainability task pane is not showing its results area; open the "
                                          "Sustainability tab of the SolidWorks Task Pane and retry")
            went_empty = _call(impact, _ARRAYS[0]) is None
            win32gui.PostMessage(win32gui.GetParent(ctrl), win32con.WM_COMMAND, _UPDATE_CTRL_ID, ctrl)
            start = time.time()
            while time.time() - start < timeout:
                now = _call(impact, _ARRAYS[0])
                if now is None:
                    went_empty = True
                elif went_empty:
                    time.sleep(0.4)
                    if all(_call(impact, a) is not None for a in _ARRAYS) and _call(impact, _ARRAYS[0]) == now:
                        return
                elif time.time() - start > 10.0:
                    break  # the request was not taken: ask once more
                time.sleep(0.04)
        raise SustainabilityError("Sustainability did not recalculate (no new results arrived); no values are "
                                  "returned because the ones shown may be out of date. " + low_memory_text())

    def _sust_export(self, objs, guard: _DialogGuard, file_type: int, base: str, folder: str) -> List[str]:
        """SaveAsReport into an empty folder; returns the files written."""
        count = len(guard.messages)
        _call(objs["EnvironmentalImpact"], "SaveAsReport", file_type, base, folder.rstrip("\\/") + "\\")
        deadline = time.time() + 3.0
        while not os.listdir(folder) and len(guard.messages) == count and time.time() < deadline:
            time.sleep(0.2)
        files = [os.path.join(folder, f) for f in os.listdir(folder) if not f.startswith("~$")]
        if not files:
            why = "; ".join(guard.messages[count:]) or "SolidWorks gave no reason"
            raise SustainabilityError(f"SolidWorks wrote no report: {why}")
        return files

    def _sust_report(self, objs, guard, path: str) -> Dict[str, Any]:
        """The parsed CSV report, checked to be about `path` and to match the API's result arrays."""
        tmp = tempfile.mkdtemp(prefix="sw_sustainability_")
        try:
            files = self._sust_export(objs, guard, REPORT_TYPES["csv"], "results", tmp)
            with open(files[0], "rb") as fh:
                raw = fh.read()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("mbcs", errors="replace")
        rep = parse_csv_report(text)
        if _name_key(rep["model"]) != _name_key(path):
            raise SustainabilityError(f"the Sustainability pane is bound to '{rep['model']}', not to the active part "
                                      f"'{path}'. Close all documents and open only this part.")
        for impact, array in zip(IMPACTS, _ARRAYS):
            vals = _call(objs["EnvironmentalImpact"], array)
            got = rep["impacts"].get(impact) or {}
            if vals is None or any(s not in got for s in _ARRAY_ORDER):
                raise SustainabilityError(f"incomplete {impact} results in the Sustainability report")
            for stage, v in zip(_ARRAY_ORDER, vals):
                if abs(got[stage] - v) > 1e-4 * max(abs(v), 1e-9):
                    raise SustainabilityError(f"{impact}/{stage}: the report says {got[stage]} and the API {v}; "
                                              "not returning results that disagree")
        return rep

    def _sust_factors(self, doc, rep: Optional[Dict[str, Any]] = None) -> Tuple[float, float]:
        """(kg per document mass unit, km per distance unit)."""
        kg = _KG_PER_MASS_UNIT.get(int(doc.Extension.GetUserPreferenceInteger(259, 0)), 1e-3)  # swUnitsMassPropMass
        unit = str((((rep or {}).get("inputs") or {}).get("Truck Transportation") or {}).get("unit") or "km").lower()
        return kg, (1.609344 if unit.startswith("mi") else 1.0)

    def _sust_read_inputs(self, objs, kg: float, km: float) -> Dict[str, Any]:
        mat, mfg, tr = objs["Material"], objs["Manufacturing"], objs["Transportation"]
        eol, imp = objs["EndOfLife"], objs["EnvironmentalImpact"]

        def name_of(table, value):
            return next((k for k, v in table.items() if v == value), f"unknown ({value})")

        return {
            "material_class": _get(mat, "MaterialClass"), "material_name": _get(mat, "MaterialName"),
            "recycled_content_pct": _get(mat, "RecycledContent"),
            "manufacturing_region": name_of(REGIONS, _get(mfg, "ManufacturingRegion")),
            "process": _get(mfg, "ManufacturingProcess"),
            "electricity_kwh_per_kg": round(_get(mfg, "PrimaryElectricity") / kg, 9),
            "natural_gas_btu_per_kg": round(_get(mfg, "PrimaryNaturalGas") / kg, 9),
            "scrap_rate_pct": _get(mfg, "PrimaryScrapRate"),
            "paint": name_of(PAINTS, _get(mfg, "Paint")),
            "built_to_last": _get(mfg, "BuiltToLast"),
            "built_to_last_unit": name_of(DURATION_UNITS, _get(mfg, "DurationType")),
            "duration_of_use": _get(imp, "DurationOfUse"),
            "duration_of_use_unit": name_of(DURATION_UNITS, _get(imp, "DurationType")),
            "use_region": name_of(REGIONS, _get(objs["PartUse"], "Region")),
            "transport_km": {m.lower(): round(_get(tr, m) * km, 6) for m in ("Train", "Truck", "Boat", "Plane")},
            "end_of_life_pct": {"recycled": _get(eol, "Recycled"), "incinerated": _get(eol, "Landfill"),
                                "landfill": _get(eol, "Incinerated")},  # swapped in the API
        }

    def _sust_fix_first_load(self, objs, kg: float, notes: List[str]) -> None:
        """Undo the per-kg-read-as-per-gram energy defaults of a part's first load by applying its material again."""
        db = find_materials_db()
        name, cls = _get(objs["Material"], "MaterialName"), _get(objs["Material"], "MaterialClass")
        hits = db.find(name, cls) if db and name else []
        defaults = hits[0][2]["processes"].get(_get(objs["Manufacturing"], "ManufacturingProcess")) if hits else None
        for prop, key in (("PrimaryElectricity", "electricity_kwh_per_kg"), ("PrimaryNaturalGas", "natural_gas_btu_per_kg")):
            default = (defaults or {}).get(key)
            if default and _get(objs["Manufacturing"], prop) / kg > 400.0 * default:
                _put(objs["Material"], "MaterialName", name)
                notes.append("SolidWorks had loaded this part's manufacturing energy about 1000 times too high (a unit "
                             "mix-up on first load). The material was applied again, which restored the defaults.")
                return

    # --- the tool ------------------------------------------------------------------------------------------

    def sustainability(self, action: str, inputs: Optional[Dict[str, Any]] = None, material_class: Optional[str] = None,
                       query: Optional[str] = None, filepath: Optional[str] = None, report_type: str = "docx",
                       overwrite: bool = False) -> Dict:
        action = str(action or "").lower()
        if action not in SUSTAINABILITY_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(SUSTAINABILITY_ACTIONS)}",
                                SwErrors.swInvalidParameter)
        try:
            if action == "list_options":
                return self._sust_list_options(material_class, query)
            if action == "status":
                return self._sust_status()
            if action == "set_inputs":
                return self._sust_set_inputs(dict(inputs or {}))
            if action == "save_report":
                return self._sust_save_report(filepath, report_type, overwrite)
            notes: List[str] = []
            with self._sust_session() as (doc, path, objs, guard):
                self._sust_fix_first_load(objs, self._sust_factors(doc)[0], notes)
                self._sust_update(objs)
                rep = self._sust_report(objs, guard, path)
                return self._sust_outcome(doc, path, objs, guard, rep, notes, action)
        except SustainabilityError as e:
            return self._result(False, str(e), e.code)
        except Exception as e:
            logger.exception("sustainability")
            return self._result(False, f"sustainability {action} error: {e}", SwErrors.swGeneralError)

    def _sust_outcome(self, doc, path, objs, guard, rep, notes: List[str], action: str) -> Dict:
        kg, km = self._sust_factors(doc, rep)
        inputs = self._sust_read_inputs(objs, kg, km)
        weight = rep["inputs"].get("Part Weight") or {}
        unit_kg = {"mg": 1e-6, "g": 1e-3, "kg": 1.0, "lb": 0.45359237, "lbs": 0.45359237}.get(str(weight.get("unit")).lower())
        data: Dict[str, Any] = {"part": path, "configuration": str(get_attr_or_call(
            get_attr_or_call(doc, "GetActiveConfiguration"), "Name")), "inputs": inputs}
        if weight.get("value") is not None and unit_kg:
            data["mass_kg"] = round(weight["value"] * unit_kg, 9)
        if guard.survey_declined:
            notes.append("Declined SolidWorks' Sustainability survey prompt, which blocks the API.")
        sw_mat = None
        try:
            got = doc.GetMaterialPropertyName2("", "")
            sw_mat = got[0] if isinstance(got, (tuple, list)) else got
        except Exception:
            pass
        if sw_mat and _name_key(sw_mat) != _name_key(inputs["material_name"]):
            notes.append(f"The assessment uses '{inputs['material_name']}' but the part's SolidWorks material is "
                         f"'{sw_mat}' (set_material changes that one).")
        if action == "get_inputs":
            data["notes"] = notes
            return self._result(True, f"Sustainability inputs of {os.path.basename(path)}", SwErrors.swSuccess, data)
        impacts = rep["impacts"]
        if not any(abs(impacts[i].get("material", 0.0)) > 0 for i in IMPACTS):
            return self._result(False, "all material impacts are zero: the material has no Sustainability data",
                                SwErrors.swGeneralError, data)
        combo = self._sust_control(_METHOD_CTRL_ID)
        data.update({"impacts": impacts, "impact_method": (_control_text(combo) if combo else None) or None,
                     "duration_note": "impacts cover duration_of_use / built_to_last parts", "notes": notes})
        c = impacts["carbon_footprint"]
        return self._result(True, f"{inputs['material_name']}, {inputs['process']}: {c.get('total')} {c['unit']}, "
                            f"{impacts['energy_consumption'].get('total')} {impacts['energy_consumption']['unit']} in total",
                            SwErrors.swSuccess, data)

    def _sust_status(self) -> Dict:
        if not self.is_connected:
            conn = self.connect()
            if not conn.get("success"):
                return conn
        db = find_materials_db()
        lic = get_attr_or_call(self._sw_app, "GetCurrentLicenseType")
        data: Dict[str, Any] = {
            "licence_type": _LICENSES.get(lic, str(lic)),
            "database": {"path": db.path, "version": db.version, "release_date": db.release_date,
                         "materials": sum(len(m) for m in db.classes.values())} if db else None,
            "word_running": self._sust_word_running(), "api_available": None}
        try:
            with self._sust_session() as (_doc, path, objs, _guard):
                data.update({"api_available": True, "edition": "full (API and editable inputs)", "part": path,
                             "material_name": _get(objs["Material"], "MaterialName")})
            msg = "Sustainability API is available on the active part"
        except SustainabilityError as e:
            data["reason"] = str(e)
            msg = f"The API was not tried: {e}"
            if "GetSustainability returned nothing" in str(e):
                data["api_available"], msg = False, str(e)
        if data["word_running"]:
            msg += ". Word is running: docx reports need it closed (csv and xml do not)"
        return self._result(True, msg, SwErrors.swSuccess, data)

    def _sust_list_options(self, material_class: Optional[str], query: Optional[str]) -> Dict:
        db = find_materials_db()
        if db is None:
            return self._result(False, "the Sustainability database (materials process.dat) is not on this PC",
                                SwErrors.swFileNotFoundError)
        data: Dict[str, Any] = {
            "regions": list(REGIONS), "paints": list(PAINTS), "duration_units": list(DURATION_UNITS),
            "report_types": list(REPORT_TYPES), "process_labels": PROCESSES,
            "database_version": f"{db.version} ({db.release_date})",
            "classes": {c: len(m) for c, m in db.classes.items()}}
        if material_class or query:
            q, ck = _name_key(query), _name_key(material_class)
            data["materials"] = {c: {m: i for m, i in mats.items() if not q or q in _name_key(m)}
                                 for c, mats in db.classes.items() if not ck or _name_key(c) == ck}
            data["materials"] = {c: m for c, m in data["materials"].items() if m}
            n = sum(len(m) for m in data["materials"].values())
            msg = f"{n} material(s); each lists its processes with their default energy use and scrap rate"
        else:
            msg = "Material classes, regions and processes. Give material_class or query to list materials"
        return self._result(True, msg, SwErrors.swSuccess, data)

    def _sust_check_inputs(self, inp: Dict[str, Any], current: Dict[str, Any], notes: List[str]) -> Dict[str, Any]:
        """Validate against the database before anything is written; resolves names to the database spelling."""
        out = dict(inp)
        db = find_materials_db()
        name = inp.get("material_name") or current["material_name"]
        cls = inp.get("material_class") or (None if inp.get("material_name") else current["material_class"])
        if inp.get("material_class") and not inp.get("material_name"):
            raise SustainabilityError("give material_name together with material_class", SwErrors.swInvalidParameter)
        info = None
        if db:
            hits = db.find(name, cls)
            if not hits and inp.get("material_name"):
                near = [m for mats in db.classes.values() for m in mats if _name_key(name)[:5] in _name_key(m)][:8]
                raise SustainabilityError(f"material '{name}'" + (f" is not in class '{cls}'" if cls else " is not in the "
                                          "Sustainability database") + (f"; similar: {', '.join(near)}" if near else ""),
                                          SwErrors.swInvalidParameter)
            if len(hits) > 1 and not cls:
                raise SustainabilityError(f"'{name}' is in several classes ({', '.join(h[0] for h in hits)}): give material_class",
                                          SwErrors.swInvalidParameter)
            if hits:
                info = hits[0][2]
                if inp.get("material_name"):
                    out["material_class"], out["material_name"] = hits[0][0], hits[0][1]
        if inp.get("process"):
            alias = process_alias(inp["process"])
            allowed = list((info or {}).get("processes") or PROCESSES)
            if alias not in allowed:
                raise SustainabilityError(f"process '{inp['process']}' is not available for {name}; use one of: "
                                          f"{', '.join(allowed)}", SwErrors.swInvalidParameter)
            out["process"] = alias
        eol = inp.get("end_of_life_pct")
        if eol is not None:
            full = {k: float(eol.get(k, 0.0)) for k in ("recycled", "incinerated", "landfill")}
            if abs(sum(full.values()) - 100.0) > 0.01:
                raise SustainabilityError(f"end_of_life_pct must add up to 100 (got {sum(full.values()):g}; omitted ones are 0)",
                                          SwErrors.swInvalidParameter)
            out["end_of_life_pct"] = full
        km = inp.get("transport_km")
        if km is not None:
            full = {k: float(km.get(k, 0.0)) for k in ("train", "truck", "boat", "plane")}
            if not any(full.values()):
                full["truck"] = 0.001
                notes.append("No transport: SolidWorks puts its default distances back when all are 0, so truck was set "
                             "to 0.001 km.")
            out["transport_km"] = full
        return out

    def _sust_set_inputs(self, inp: Dict[str, Any]) -> Dict:
        if not inp:
            return self._result(False, "give inputs, e.g. {\"material_name\": \"ABS\", \"process\": \"injection_mold\"}",
                                SwErrors.swInvalidParameter)
        notes: List[str] = []
        with self._sust_session() as (doc, path, objs, guard):
            # The report proves which document the pane is bound to: nothing is written before that.
            self._sust_fix_first_load(objs, self._sust_factors(doc)[0], notes)
            self._sust_update(objs)
            rep = self._sust_report(objs, guard, path)
            kg, km = self._sust_factors(doc, rep)
            before = self._sust_read_inputs(objs, kg, km)
            want = self._sust_check_inputs(inp, before, notes)
            # A new material resets the regions, a region the transport, a material or process the usage values, and
            # writes made while the pane is still reacting to one of these are lost. So: one stage at a time, each
            # followed by a recalculation, then again for whatever did not stick.
            asked = dict(want)
            if any(want.get(k) for k in ("material_name", "process")):
                for k in ("manufacturing_region", "use_region"):
                    if before[k] in REGIONS:
                        want.setdefault(k, before[k])
                if not asked.get("manufacturing_region") and not asked.get("use_region") and any(before["transport_km"].values()):
                    want.setdefault("transport_km", before["transport_km"])
                want.setdefault("end_of_life_pct", before["end_of_life_pct"])
            mat = objs["Material"]
            todo = dict(want)
            for _pass in range(3):
                for stage in (("material_class", "material_name"), ("process",), ("manufacturing_region", "use_region"), None):
                    keys = [k for k in todo if (k in stage if stage else k not in _STAGED_INPUTS) and todo[k] is not None]
                    if keys:
                        self._sust_write({k: want[k] for k in keys}, want, objs, kg, km)
                        self._sust_update(objs)
                    if "process" in keys:
                        # Loads the process's own energy and scrap; before the recalculation it would undo the process.
                        _put(mat, "MaterialName", _get(mat, "MaterialName"))
                        self._sust_update(objs)
                now = self._sust_read_inputs(objs, kg, km)
                todo = {k: want[k] for k in self._sust_differences(want, now)}
                if not todo:
                    break
                if set(todo) & set(_STAGED_INPUTS):  # these reset what comes after them
                    todo.update({k: v for k, v in want.items() if k not in _STAGED_INPUTS})
            if set(todo) - set(asked):
                notes.append(f"Could not keep the earlier value of: {', '.join(sorted(set(todo) - set(asked)))}.")
            want = asked
            rep = self._sust_report(objs, guard, path)
            res = self._sust_outcome(doc, path, objs, guard, rep, notes, "results")
        after = (res.get("data") or {}).get("inputs") or {}
        refused = self._sust_differences(want, after)
        res["data"]["refused"] = refused
        res["data"]["changed_as_side_effect"] = {
            k: {"before": before[k], "after": v} for k, v in after.items() if k not in want and before.get(k) != v}
        if refused:
            # Recycled content is fixed for many materials (SOLIDWORKS resets it): not a fault of the tool.
            fixed = set(refused) == {"recycled_content_pct"}
            res = self._result(False, "SolidWorks did not keep: " + "; ".join(
                f"{k} (asked {v['asked']}, is {v['is']})" for k, v in refused.items()) +
                ". The other inputs were set." + (" SOLIDWORKS fixes the recycled content of many materials: use the value it "
                                                "gives, or choose another material." if fixed else ""),
                SwErrors.swInvalidParameter if fixed else SwErrors.swGeneralError, res["data"])
        elif res.get("success"):
            res["message"] = "Inputs set and read back. " + res["message"] + ". Save the part to keep them"
        return res

    @staticmethod
    def _sust_write(values: Dict[str, Any], want: Dict[str, Any], objs, kg: float, km: float) -> None:
        mat, mfg, tr, imp = (objs[n] for n in ("Material", "Manufacturing", "Transportation", "EnvironmentalImpact"))
        if values.get("material_name") or values.get("material_class"):
            _put(mat, "MaterialClass", want["material_class"])
            _put(mat, "MaterialName", want["material_name"])
        if values.get("process"):
            _put(mfg, "ManufacturingProcess", values["process"])
        for key, obj, prop, conv in (
                ("manufacturing_region", mfg, "ManufacturingRegion", REGIONS.get),
                ("use_region", objs["PartUse"], "Region", REGIONS.get),
                ("recycled_content_pct", mat, "RecycledContent", float),
                ("electricity_kwh_per_kg", mfg, "PrimaryElectricity", lambda v: float(v) * kg),
                ("natural_gas_btu_per_kg", mfg, "PrimaryNaturalGas", lambda v: float(v) * kg),
                ("scrap_rate_pct", mfg, "PrimaryScrapRate", float),
                ("paint", mfg, "Paint", PAINTS.get),
                ("built_to_last_unit", mfg, "DurationType", DURATION_UNITS.get),
                ("built_to_last", mfg, "BuiltToLast", float),
                ("duration_of_use_unit", imp, "DurationType", DURATION_UNITS.get),
                ("duration_of_use", imp, "DurationOfUse", float)):
            if values.get(key) is not None:
                _put(obj, prop, conv(values[key]))
        for mode, dist in (values.get("transport_km") or {}).items():
            _put(tr, mode.capitalize(), dist / km)
        eol = values.get("end_of_life_pct")
        if eol:
            _put(objs["EndOfLife"], "Recycled", eol["recycled"])
            _put(objs["EndOfLife"], "Landfill", eol["incinerated"])  # swapped in the API
            _put(objs["EndOfLife"], "Incinerated", eol["landfill"])

    @staticmethod
    def _sust_differences(want: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
        def same(a, b):
            if isinstance(a, dict):
                return all(same(v, (b or {}).get(k)) for k, v in a.items())
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return abs(a - b) <= max(1e-6, 1e-4 * abs(a))
            return _name_key(a) == _name_key(b)
        return {k: {"asked": v, "is": after.get(k)} for k, v in want.items() if v is not None and not same(v, after.get(k))}

    @staticmethod
    def _sust_word_running() -> bool:
        import subprocess
        try:
            out = subprocess.run(["tasklist", "/fi", "imagename eq WINWORD.EXE", "/nh"], capture_output=True, text=True,
                                 timeout=15, stdin=subprocess.DEVNULL, creationflags=0x08000000).stdout
            return "winword.exe" in out.lower()
        except Exception:
            return False

    def _sust_save_report(self, filepath: Optional[str], report_type: str, overwrite: bool) -> Dict:
        if not filepath:
            return self._result(False, "filepath (the report file to write) is required", SwErrors.swInvalidParameter)
        target = os.path.abspath(filepath)
        ext = os.path.splitext(target)[1].lower().lstrip(".")
        kind = ext if ext in REPORT_TYPES else str(report_type or "docx").lower()
        if ext not in REPORT_TYPES:
            target += "." + kind
        if kind not in REPORT_TYPES:
            return self._result(False, f"report_type must be one of: {', '.join(REPORT_TYPES)}", SwErrors.swInvalidParameter)
        problem = folder_write_problem(os.path.dirname(target))
        if problem:
            return self._result(False, problem, SwErrors.swInvalidParameter)
        if os.path.exists(target) and not overwrite:
            return self._result(False, f"{target} exists; pass overwrite=true to replace it", SwErrors.swInvalidParameter)
        if kind == "docx" and self._sust_word_running():
            return self._result(False, "SolidWorks cannot write the docx report while Microsoft Word is running. Ask the "
                                "user to save and close Word, or use csv or xml", SwErrors.swInvalidCall)
        notes: List[str] = []
        tmp = tempfile.mkdtemp(prefix="sw_sustainability_")
        try:
            with self._sust_session() as (doc, path, objs, guard):
                self._sust_fix_first_load(objs, self._sust_factors(doc)[0], notes)
                self._sust_update(objs)
                self._sust_report(objs, guard, path)  # right document, fresh and consistent results
                base = os.path.splitext(os.path.basename(target))[0]
                files = self._sust_export(objs, guard, REPORT_TYPES[kind], base, tmp)
            deadline = time.time() + 20.0
            while True:
                try:
                    shutil.copyfile(files[0], target)
                    break
                except PermissionError:  # Word may still hold the new document
                    if time.time() > deadline:
                        raise
                    time.sleep(1.0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        size = os.path.getsize(target) if os.path.isfile(target) else 0
        return self._result(size > 0, f"Report saved: {target} ({size} bytes)" if size else f"{target} is empty",
                            SwErrors.swSuccess if size else SwErrors.swGeneralError,
                            {"filepath": target, "bytes": size, "notes": notes})
