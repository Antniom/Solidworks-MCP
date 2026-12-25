"""
SOLIDWORKS Toolbox parts at a chosen size (MCP-077).

Toolbox library parts hold only 'Default'/'PreviewCfg'; the sizes live in the Toolbox database
(<Toolbox data folder>/lang/<language>/swbrowser.sldedb, SQLite), and only the Toolbox browser UI
turns a size into a configuration. There is no public API for that, so this module reads the same
tables the browser uses:
    <STD>_TYPE_<group>   one row per part file: ConfigurationTable, DataTable
    <STD>_CFG_...        one row per grid item: Dimension ('name@feature'), ValueList ('{[FIELD]}',
                         '{<GridN>}', '$IF$...$ENDIF$'), AltDataSource + RelationField for sub-tables
    <STD>_DATA_...       one row per size
and writes a standalone part file at that size: the library part is saved as a copy in the project
(never modified), its driving dimensions are set from the table, it is marked 'not a Toolbox part'
(so the Toolbox add-in leaves it alone) and its Description/configuration name follow the standard.
"""
import glob
import logging
import os
import re
import sqlite3

import pythoncom
import win32com.client
from typing import Any, Dict, List, Optional, Tuple

from ..constants import SwErrors
from ..core.com_compat import byref_int, com_out, describe_load_errors, get_attr_or_call, open_doc6

logger = logging.getLogger(__name__)

DEFAULT_TOOLBOX_DIR = r"C:\SOLIDWORKS Data"
_SAFE_NUM = re.compile(r"^[\d\s\.\+\-\*/\(\)eE]+$")


def _norm(v: Any) -> str:
    return re.sub(r"\s+", "", str(v if v is not None else "")).lower()


def _same(a: Any, b: Any) -> bool:
    try:
        return abs(float(str(a).strip()) - float(str(b).strip())) < 1e-6
    except (TypeError, ValueError):
        return _norm(a) == _norm(b)


def _num(text: str) -> Optional[float]:
    t = str(text).strip()
    if not t or not _SAFE_NUM.match(t):
        return None
    try:
        return float(eval(t, {"__builtins__": {}}, {}))  # digits and + - * / ( ) only
    except Exception:
        return None


class ToolboxDB:
    """Read-only access to the Toolbox size database."""

    def __init__(self, toolbox_dir: str):
        self.toolbox_dir = toolbox_dir
        cands = sorted(glob.glob(os.path.join(glob.escape(toolbox_dir), "lang", "*", "swbrowser.sldedb")))
        eng = [c for c in cands if os.sep + "english" + os.sep in c.lower()]
        if not (eng or cands):
            raise FileNotFoundError(f"No swbrowser.sldedb under {toolbox_dir}\\lang. Set SW_MCP_TOOLBOX_DIR to the Toolbox "
                                    "data folder (Tools > Options > Hole Wizard/Toolbox)")
        self.path = (eng or cands)[0]
        self.con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        self.tables = {n.lower(): n for (n,) in self.con.execute("select name from sqlite_master where type='table'")}

    def cols(self, table: str) -> List[str]:
        return [r[1] for r in self.con.execute(f'pragma table_info("{table}")')]

    def rows(self, table: str) -> List[Dict[str, Any]]:
        real = self.tables.get(table.lower())
        if not real:
            return []
        cur = self.con.execute(f'select * from "{real}"')
        names = [d[0] for d in cur.description]
        out = [dict(zip(names, r)) for r in cur.fetchall()]
        if "enabled" in names:
            out = [r for r in out if r.get("enabled") in (1, "1", True, None)]
        return out

    def find_type(self, part_path: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
        """(standard prefix, type row) for a Toolbox part file, matched on standard folder + file name."""
        rel = os.path.relpath(os.path.abspath(part_path), os.path.join(self.toolbox_dir, "browser"))
        std_folder = rel.split(os.sep)[0].lower()
        base = os.path.basename(part_path).lower()
        hits = []
        for low, real in self.tables.items():
            if "_type_" not in low:
                continue
            if "filename" not in [c.lower() for c in self.cols(real)]:
                continue
            for r in self.rows(real):
                fn = str(r.get("Filename") or r.get("FileName") or "").replace("/", "\\")
                if fn and os.path.basename(fn).lower() == base:
                    hits.append((real.split("_")[0], r, fn.split("\\")[0].lower() == std_folder))
        if not hits:
            return None, None
        hits.sort(key=lambda h: not h[2])
        return hits[0][0], hits[0][1]


class _Resolver:
    """Evaluates one Toolbox configuration table for a chosen size and options."""

    def __init__(self, db: ToolboxDB, prefix: str, type_row: Dict[str, Any]):
        self.db, self.prefix = db, prefix
        self.cfg = sorted(db.rows(self._tab(type_row["ConfigurationTable"])), key=lambda r: int(r["Grid_Item_Number"]))
        self.data = db.rows(self._tab(type_row["DataTable"]))
        self.controller = next((r for r in self.cfg if str(r.get("Controller")) in ("1", "True")), None)
        self.grid: Dict[int, str] = {}
        self.ctx: Dict[int, Dict[str, Any]] = {}
        self.main: Dict[str, Any] = {}

    def _tab(self, name: str) -> str:
        n = str(name or "").strip()
        return self.prefix + "_" + n[1:] if n.startswith("+") else n

    @staticmethod
    def _field(row: Dict[str, Any], name: str) -> Optional[Any]:
        for k, v in row.items():
            if k.lower() == name.lower():
                return v
        return None

    def render(self, text: str, row: Optional[Dict[str, Any]], lenient: bool = False) -> Optional[str]:
        t = str(text or "")
        if t.startswith("{") and t.endswith("}"):
            t = t[1:-1]
        m = re.search(r"\$IF\$(.*)\$ENDIF\$", t, re.I | re.S)
        if m:
            chosen = ""
            for branch in m.group(1).split("|"):
                cond, _, val = branch.partition(":")
                left, _, right = cond.partition("=")
                lv, rv = self.render(left, row), self.render(right, row)
                if lv is not None and rv is not None and _same(lv, rv):
                    chosen = val
                    break
            t = t[:m.start()] + chosen + t[m.end():]
        missing = False

        def grid(mo):
            nonlocal missing
            n = int(mo.group(1))
            if n not in self.grid:
                missing = not lenient
                return ""
            return str(self.grid[n])

        def field(mo):
            nonlocal missing
            v = self._field(row or {}, mo.group(1))
            if v is None:
                v = self._field(self.main, mo.group(1))
            if v is None:
                missing = not lenient
                return ""
            return str(v)

        t = re.sub(r"<grid(-?\d+)>", grid, t, flags=re.I)
        t = re.sub(r"\[([^\[\]=]+)\]", field, t)
        return None if missing else t

    def _relation_ok(self, rel: str, cand: Dict[str, Any]) -> bool:
        for a, b in re.findall(r"\[([^=\]]+)=([^\]]*)\]", str(rel or "")):
            a, b = a.strip(), b.strip()
            if b.lower().startswith("controller@"):
                key = b.split("@", 1)[1]
                want = self._field(self.main, key)
                if want is None:
                    named = next((r for r in self.cfg if _norm(r.get("Grid_Item_Name")) == _norm(key)), None)
                    want = self.grid.get(int(named["Grid_Item_Number"])) if named else None
                if want is None:
                    continue
            elif re.match(r"<grid-?\d+>", b, re.I):
                want = self.grid.get(int(re.findall(r"-?\d+", b)[0]))
                if want is None:
                    return False
            else:
                want = b
            have = self._field(cand, a)
            if have is None or not _same(have, want):
                return False
        return True

    def sizes(self) -> List[str]:
        if not self.controller:
            return []
        return [s for s in (self.render(self.controller["ValueList"], r) for r in self.data) if s]

    def options(self, row: Dict[str, Any]) -> List[str]:
        src = str(row.get("AltDataSource") or "")
        if not src:
            return []
        cands = [c for c in self.db.rows(self._tab(src)) if self._relation_ok(row.get("RelationField"), c)]
        return [v for v in (self.render(row["ValueList"], c) for c in cands) if v is not None]

    def solve(self, size: str, opts: Dict[str, Any]) -> Dict[str, Any]:
        if not self.controller:
            raise ValueError("configuration table has no size controller")
        main = [r for r in self.data if _same(self.render(self.controller["ValueList"], r) or "", size)]
        if not main:
            raise ValueError(f"size '{size}' not in table; sizes: {self.sizes()}")
        self.main = main[0]
        cnum = int(self.controller["Grid_Item_Number"])
        self.grid[cnum] = self.render(self.controller["ValueList"], self.main)
        given = {_norm(k): v for k, v in (opts or {}).items()}
        unresolved = [r for r in self.cfg if int(r["Grid_Item_Number"]) != cnum]
        warnings: List[str] = []
        for _ in range(4):
            left = []
            for r in unresolved:
                n, name = int(r["Grid_Item_Number"]), r.get("Grid_Item_Name") or ""
                if str(r.get("Dimension") or "").upper() == "SUPPRESSION":
                    continue
                src = str(r.get("AltDataSource") or "")
                if src:
                    cands = [c for c in self.db.rows(self._tab(src)) if self._relation_ok(r.get("RelationField"), c)]
                    vals = [(self.render(r["ValueList"], c), c) for c in cands]
                    vals = [(v, c) for v, c in vals if v is not None]
                    if not vals:
                        left.append(r)
                        continue
                    pick = vals[0]
                    if _norm(name) in given:
                        m = [vc for vc in vals if _same(vc[0], given[_norm(name)])]
                        if not m:
                            raise ValueError(f"'{name}' = {given[_norm(name)]} not available for {size}; options: "
                                             f"{[v for v, _ in vals]}")
                        pick = m[0]
                    self.grid[n], self.ctx[n] = pick[0], pick[1]
                else:
                    v = self.render(r.get("ValueList"), self.main)
                    if v is None:
                        left.append(r)
                        continue
                    if _norm(name) in given and str(r.get("Grid_Item_Type", "")).upper() in ("EDIT", "NUMERIC_COMBO"):
                        v = str(given[_norm(name)])
                    self.grid[n] = v
            if not left or len(left) == len(unresolved):
                unresolved = left
                break
            unresolved = left
        for r in unresolved:
            if r.get("Dimension"):
                warnings.append(f"grid {r['Grid_Item_Number']} ({r.get('Dimension')}) could not be resolved")
        dims: Dict[str, float] = {}
        for r in self.cfg:
            d = str(r.get("Dimension") or "")
            n = int(r["Grid_Item_Number"])
            if not d or d.upper() == "SUPPRESSION" or n not in self.grid:
                continue
            if str(r.get("NoUnitConversion")) in ("1", "True"):
                continue  # angles and counts keep the library value
            val = _num(self.grid[n])
            if val is None:
                warnings.append(f"{d}: '{self.grid[n]}' is not a number")
                continue
            dims[d] = val
        for r in self.cfg:  # names/designations: render leniently (they reference display-only grids)
            if _norm(r.get("Grid_Item_Name")) in ("configurationname", "designation", "base_name"):
                v = self.render(r.get("ValueList"), self.main, lenient=True)
                if v is not None:
                    self.grid[int(r["Grid_Item_Number"])] = v
        name_row = next((r for r in self.cfg if _norm(r.get("Grid_Item_Name")) == "configurationname"
                         and int(r["Grid_Item_Number"]) > 0), None) or \
            next((r for r in self.cfg if _norm(r.get("Grid_Item_Name")) == "configurationname"), None)
        cfg_name = self.grid.get(int(name_row["Grid_Item_Number"])) if name_row else None
        des_row = next((r for r in self.cfg if _norm(r.get("Grid_Item_Name")) == "designation"), None)
        designation = self.grid.get(int(des_row["Grid_Item_Number"])) if des_row else None
        named = {}
        for r in self.cfg:
            nm = r.get("Grid_Item_Name") or ""
            if nm and not nm.startswith("*") and not nm.startswith("(") and int(r["Grid_Item_Number"]) in self.grid \
                    and str(r.get("Grid_Item_Type", "")).upper() != "HIDDEN":
                named[nm] = self.grid[int(r["Grid_Item_Number"])]
        cfg_name = re.sub(r"\s*-+\s*$", "", (cfg_name or "").strip()) or f"{size}"
        return {"configuration_name": cfg_name, "designation": (designation or cfg_name).strip(),
                "dimensions_mm": dims, "selections": named, "warnings": warnings}


class ToolboxOperations:
    """Mixin: Toolbox parts at a given size."""

    @staticmethod
    def _toolbox_dir(part_path: str = "") -> str:
        """Data folder with the size database: the one the part itself lies in, else the configured ones."""
        from ..core.fs_policy import toolbox_data_dirs
        folder, above = "", os.path.dirname(os.path.abspath(part_path)) if part_path else ""
        cands = []
        while above and above != folder:
            cands.append(above)
            folder, above = above, os.path.dirname(above)
        configured = toolbox_data_dirs()
        for d in cands + configured:
            if glob.glob(os.path.join(glob.escape(d), "lang", "*", "swbrowser.sldedb")):
                return d
        return configured[0] if configured else DEFAULT_TOOLBOX_DIR

    def toolbox_part(self, action: str = "create", part_path: str = "", size: Optional[str] = None,
                     options: Optional[Dict[str, Any]] = None, output_folder: Optional[str] = None,
                     file_name: Optional[str] = None, overwrite: bool = False) -> Dict[str, Any]:
        """
        action 'sizes': sizes in the Toolbox table for part_path, plus each option's choices for 'size' if given.
        action 'create': save the library part as a standalone part at that size in output_folder
        (file name = the standard's configuration name unless file_name is given); returns its path and box.
        """
        tdir = self._toolbox_dir(part_path)
        if not part_path or not os.path.exists(part_path):
            return self._result(False, f"Toolbox part not found: {part_path}", SwErrors.swFileNotFoundError)
        try:
            db = ToolboxDB(tdir)
            prefix, trow = db.find_type(part_path)
            if not trow:
                return self._result(False, f"'{os.path.basename(part_path)}' is not in the Toolbox database "
                                           f"({db.path})", SwErrors.swInvalidParameter)
            res = _Resolver(db, prefix, trow)
            info = {"standard_table": f"{prefix}: {trow.get('ConfigurationTable')} / {trow.get('DataTable')}",
                    "title": trow.get("Title") or trow.get("Name")}
            if action == "sizes":
                info["sizes"] = res.sizes()
                if size:
                    sol = res.solve(size, options or {})
                    info["for_size"] = sol
                    info["options"] = {r.get("Grid_Item_Name"): res.options(r) for r in res.cfg
                                       if r.get("AltDataSource") and str(r.get("Grid_Item_Type", "")).upper()
                                       in ("STRING_COMBO", "NUMERIC_COMBO") and str(r.get("Dimension")).upper()
                                       != "SUPPRESSION"}
                return self._result(True, f"{len(info['sizes'])} size(s)", SwErrors.swSuccess, info)
            if not size:
                return self._result(False, "size is required for action 'create'", SwErrors.swInvalidParameter)
            sol = res.solve(size, options or {})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            logger.exception("toolbox db")
            return self._result(False, f"Toolbox database error: {e}", SwErrors.swOperationFailed)

        if not output_folder:
            return self._result(False, "output_folder is required for action 'create'", SwErrors.swInvalidParameter)
        from ..core import get_fs_policy
        stem = re.sub(r'[\\/:*?"<>|]+', "_", file_name or sol["designation"]).strip(" .")
        ok, target, msg = get_fs_policy().validate_path(os.path.join(output_folder, stem + ".SLDPRT"),
                                                        must_exist=False)
        if not ok:
            return self._result(False, f"Filesystem security violation: {msg}", SwErrors.swFileNotFoundError)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        data = dict(info, **sol, path=target)
        if os.path.exists(target) and not overwrite:
            data["reused"] = True
            return self._result(True, f"Exists, reused: {target}", SwErrors.swSuccess, data)

        if not self.is_connected:
            r = self.connect()
            if not r["success"]:
                return r
        app = self._sw_app
        # open_doc6/com_out: with early binding OpenDoc6 returns (doc, errors, warnings) and the old code
        # failed with "'tuple' object has no attribute 'Extension'" (Dec 2026 report).
        doc, open_err, _ = open_doc6(app, part_path, 1, 1)
        if doc is None:
            return self._result(False, f"Could not open {part_path}: {describe_load_errors(open_err)}",
                                SwErrors.swFileLoadError)
        e, w = byref_int(0), byref_int(0)
        try:
            null = win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)
            ok, (save_err, _) = com_out(doc.Extension.SaveAs3(target, 0, 1, null, null, e, w), e, w)  # silent; doc now IS the copy
            if not ok:
                return self._result(False, f"SaveAs to {target} failed (error {save_err})", SwErrors.swOperationFailed)
            try:
                doc.Extension.ToolboxPartType = 0  # swNotAToolboxPart: the Toolbox add-in leaves it alone
            except Exception as ex:
                data.setdefault("warnings", []).append(f"ToolboxPartType: {ex}")
            set_ok, failed = [], []
            for dname, mm in sol["dimensions_mm"].items():
                try:
                    dim = doc.Parameter(dname)
                    if dim is None:
                        failed.append(dname)
                        continue
                    dim.SetSystemValue3(mm / 1000.0, 2, win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, []))  # all configurations
                    set_ok.append(dname)
                except Exception as ex:
                    failed.append(f"{dname}: {ex}")
            try:
                for cname in list(get_attr_or_call(doc, "GetConfigurationNames") or []):
                    if cname != "Default":
                        doc.DeleteConfiguration2(cname)
                cfg = doc.GetConfigurationByName("Default")
                if cfg is not None:
                    cfg.Name = sol["configuration_name"][:255]
            except Exception as ex:
                data.setdefault("warnings", []).append(f"configuration rename: {ex}")
            try:
                cpm = doc.Extension.CustomPropertyManager("")
                cpm.Add3("Description", 30, sol["designation"], 2)
                cpm.Add3("Source", 30, "BUY (Toolbox)", 2)
            except Exception as ex:
                data.setdefault("warnings", []).append(f"properties: {ex}")
            doc.ForceRebuild3(False)
            box = None
            try:
                b = list(doc.GetPartBox(True))
                box = [round((b[i + 3] - b[i]) * 1000.0, 3) for i in range(3)]
            except Exception:
                pass
            com_out(doc.Save3(1, e, w), e, w)
            data.update(dimensions_set=set_ok, dimensions_failed=failed, box_mm=box)
            msg = f"Created {target}" + (f"; {len(failed)} dimension(s) not set" if failed else "")
            return self._result(not failed or bool(set_ok), msg, SwErrors.swSuccess, data)
        finally:
            try:
                app.CloseDoc(str(get_attr_or_call(doc, "GetPathName") or get_attr_or_call(doc, "GetTitle")))
            except Exception:
                pass
