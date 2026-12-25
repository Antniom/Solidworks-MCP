"""
Thermal analysis tools (SOLIDWORKS Simulation thermal studies).

Face sets are given as a list of face specs, resolved against the solid bodies of the active
part (a multi-body part is the intended thermal model: one body per material):

    {"point": [x, y, z]}                         face(s) through this point (mm); add "body" if several bodies touch it
    {"body": "Foam", "normal": "+X"}            every planar face of that body whose outward normal is +X
    {"body": "Foam", "normal": "+X", "at": 300} ... and that lies on x = 300 mm (tolerance "tol", default 0.5 mm)
    {"body": "Foam", "all": true}               every face of the body
    optional on any spec: "within": {"x": [a, b], "y": [a, b], "z": [a, b]} filters on the face's box centre (mm)

"body" matches the body name exactly (case-insensitive), else as a unique substring; "*" means every body.
Every resolution reports the face count and the total area so it can be checked against a hand value.
"""

import logging
import time
import math
from typing import Any, Dict, List, Optional, Tuple

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, byref_int, byref_bool
from ..utils import resolve_materials_db

logger = logging.getLogger(__name__)

THERMAL_STEADY_STATE = 1
TEMP_UNIT_KELVIN = 0
TEMP_UNIT_CELSIUS = 2
UNIT_SI = 0
THERMAL_COMP = {"temperature": 0, "gradient": 4, "heat_flux": 8}

_AXES = {"X": 0, "Y": 1, "Z": 2}


def _null_dispatch():
    return win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)


def _seq(v):
    if v is None:
        return []
    if hasattr(v, "ArrayData"):
        v = v.ArrayData
    try:
        return list(v)
    except TypeError:
        return [v]


class ThermalOperations:
    """Mixin: thermal loads, per-body study materials and thermal results."""

    # ------------------------------------------------------------------ face resolution
    @staticmethod
    def _parse_normal(text: Any) -> Optional[Tuple[int, float]]:
        t = str(text or "").strip().upper()
        sign = -1.0 if t.startswith("-") else 1.0
        ax = t.lstrip("+-")
        if ax not in _AXES:
            return None
        return _AXES[ax], sign

    @staticmethod
    def _body_name(body) -> str:
        for getter in ("Name", "GetSelectionId"):
            try:
                v = get_attr_or_call(body, getter)
                if v:
                    return str(v)
            except Exception:
                continue
        try:
            feats = _seq(get_attr_or_call(body, "GetFeatures"))
            if feats:
                return str(get_attr_or_call(feats[0], "Name") or "")
        except Exception:
            pass
        return ""

    @classmethod
    def _match_bodies(cls, bodies, name: Optional[str]):
        if not name or name == "*":
            return list(bodies), None
        low = str(name).lower()
        exact = [b for b in bodies if cls._body_name(b).lower() == low]
        if exact:
            return exact, None
        sub = [b for b in bodies if low in cls._body_name(b).lower()]
        if len(sub) == 1:
            return sub, None
        if not sub:
            # A body renamed by later features (split line, combine): match the feature in its history.
            hist = []
            for b in bodies:
                try:
                    feats = _seq(get_attr_or_call(b, "GetFeatures"))
                except Exception:
                    feats = []
                if any(str(get_attr_or_call(f, "Name")).lower() == low for f in feats):
                    hist.append(b)
            if hist:
                return hist, None
            return [], f"no body named '{name}' (have: {[cls._body_name(b) for b in bodies]})"
        return [], f"body '{name}' is ambiguous: {[cls._body_name(b) for b in sub]}"

    @staticmethod
    def _face_box_centre_mm(face) -> Optional[List[float]]:
        try:
            box = _seq(get_attr_or_call(face, "GetBox"))
            if len(box) >= 6:
                return [(box[i] + box[i + 3]) * 500.0 for i in range(3)]
        except Exception:
            pass
        return None

    @staticmethod
    def _planar_normal(face) -> Optional[List[float]]:
        try:
            surf = get_attr_or_call(face, "GetSurface")
            if not get_attr_or_call(surf, "IsPlane"):
                return None
            n = _seq(get_attr_or_call(face, "Normal"))
            if len(n) >= 3:
                return [float(v) for v in n[:3]]
        except Exception:
            pass
        return None

    @staticmethod
    def _within(centre, within) -> bool:
        if not within or centre is None:
            return True
        for key, idx in (("x", 0), ("y", 1), ("z", 2)):
            rng = within.get(key) if isinstance(within, dict) else None
            if rng and not (float(rng[0]) - 1e-6 <= centre[idx] <= float(rng[1]) + 1e-6):
                return False
        return True

    def _thermal_bodies(self, doc) -> List[Any]:
        out: List[Any] = []

        def walk(v):
            if v is None or isinstance(v, (str, bytes, int, float, bool)):
                return
            if isinstance(v, (tuple, list)):
                for x in v:
                    walk(x)
                return
            if hasattr(v, "ArrayData"):
                walk(v.ArrayData)
                return
            if type(v).__name__ == "PyIDispatch":
                v = win32com.client.Dispatch(v)
            out.append(v)

        walk(doc.GetBodies2(0, False))  # swSolidBody
        return out

    def _resolve_face_specs(self, doc, specs) -> Tuple[List[Any], Dict[str, Any], Optional[str]]:
        """Return (faces, summary, error)."""
        if isinstance(specs, dict):
            specs = [specs]
        bodies = self._thermal_bodies(doc)
        if not bodies:
            return [], {}, "active document has no solid bodies (thermal tools need the thermal model part active)"
        faces: List[Any] = []
        seen = set()
        per_spec = []
        for i, spec in enumerate(specs or []):
            if not isinstance(spec, dict):
                return [], {}, f"face spec {i + 1} is not an object"
            tol = float(spec.get("tol", 0.5))
            cand_bodies, berr = self._match_bodies(bodies, spec.get("body"))
            if berr:
                return [], {}, f"face spec {i + 1}: {berr}"
            hits = []
            if spec.get("point") is not None:
                p = [float(v) / 1000.0 for v in spec["point"]]
                for b in cand_bodies:
                    for f in _seq(get_attr_or_call(b, "GetFaces")):
                        try:
                            cp = _seq(f.GetClosestPointOn(p[0], p[1], p[2]))
                            d = math.dist(cp[:3], p) * 1000.0
                        except Exception:
                            continue
                        if d <= max(tol, 0.01):
                            hits.append((b, f))
                if len({self._body_name(b) for b, _ in hits}) > 1 and not spec.get("body"):
                    return [], {}, (f"face spec {i + 1}: point {spec['point']} lies on faces of several bodies "
                                    f"{sorted({self._body_name(b) for b, _ in hits})}; add \"body\"")
            elif spec.get("normal"):
                nrm = self._parse_normal(spec["normal"])
                if nrm is None:
                    return [], {}, f"face spec {i + 1}: normal must be +X/-X/+Y/-Y/+Z/-Z"
                axis, sign = nrm
                for b in cand_bodies:
                    for f in _seq(get_attr_or_call(b, "GetFaces")):
                        n = self._planar_normal(f)
                        if n is None or n[axis] * sign < 0.999:
                            continue
                        c = self._face_box_centre_mm(f)
                        if spec.get("at") is not None and (c is None or abs(c[axis] - float(spec["at"])) > tol):
                            continue
                        if not self._within(c, spec.get("within")):
                            continue
                        hits.append((b, f))
            elif spec.get("all"):
                for b in cand_bodies:
                    for f in _seq(get_attr_or_call(b, "GetFaces")):
                        if self._within(self._face_box_centre_mm(f), spec.get("within")):
                            hits.append((b, f))
            else:
                return [], {}, f"face spec {i + 1}: give \"point\", \"normal\" or \"all\""
            area = 0.0
            added = 0
            for b, f in hits:
                key = id(f)
                try:
                    a = float(get_attr_or_call(f, "GetArea")) * 1e6
                except Exception:
                    a = 0.0
                # COM wrappers differ per call; dedupe on body name + rounded area + centre
                c = self._face_box_centre_mm(f) or [0, 0, 0]
                key = (self._body_name(b), round(a, 3), tuple(round(v, 3) for v in c))
                if key in seen:
                    continue
                seen.add(key)
                faces.append(f)
                area += a
                added += 1
            if added == 0:
                return [], {}, f"face spec {i + 1} matched no face: {spec}"
            per_spec.append({"spec": spec, "faces": added, "area_mm2": round(area, 2),
                             "bodies": sorted({self._body_name(b) for b, _ in hits})})
        total = sum(s["area_mm2"] for s in per_spec)
        return faces, {"face_count": len(faces), "area_mm2": round(total, 2), "area_m2": round(total / 1e6, 6),
                       "per_spec": per_spec}, None

    # ------------------------------------------------------------------ study access helpers
    def _thermal_study(self, study_name: Optional[str]):
        doc, err = self._validate_doc_for_simulation()
        if err:
            return None, None, err
        ok, msg, study = self._get_active_study(study_name)
        if not ok or not study:
            return doc, None, self._result(False, msg, SwErrors.swSimulationError)
        if int(get_attr_or_call(study, "AnalysisType") or -1) != 3:
            return doc, None, self._result(False, f"Study '{study.Name}' is not a thermal study.",
                                           SwErrors.swInvalidParameters)
        return doc, study, None

    # ------------------------------------------------------------------ loads
    def add_thermal_load(
        self,
        load_type: str = "convection",
        faces: Optional[List[Dict[str, Any]]] = None,
        value: Optional[float] = None,
        bulk_temperature_c: Optional[float] = None,
        study_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Thermal boundary condition on a face set.

        load_type:
          'convection'  value = film coefficient h (W/m²K), bulk_temperature_c = fluid temperature (°C)
          'temperature' value = fixed temperature (°C)
          'heat_flux'   value = W/m² into the faces
          'heat_power'  value = W in total over the faces
          'radiation'   value = emissivity (0..1), bulk_temperature_c = ambient temperature (°C), surface to
                        ambient (view factor 1)
        """
        doc, study, err = self._thermal_study(study_name)
        if err:
            return err
        lt = (load_type or "").strip().lower()
        if lt not in ("convection", "temperature", "heat_flux", "heat_power", "radiation"):
            return self._result(False, f"Unknown load_type '{load_type}' (convection, temperature, heat_flux, heat_power, "
                                       "radiation).", SwErrors.swInvalidParameters)
        if value is None:
            return self._result(False, "value is required.", SwErrors.swInvalidParameters)
        if lt in ("convection", "radiation") and bulk_temperature_c is None:
            return self._result(False, f"{lt} needs bulk_temperature_c.", SwErrors.swInvalidParameters)
        if lt == "radiation" and not (0.0 < float(value) <= 1.0):
            return self._result(False, "radiation value is the emissivity, between 0 and 1.", SwErrors.swInvalidParameters)
        flist, summary, ferr = self._resolve_face_specs(doc, faces)
        if ferr:
            return self._result(False, ferr, SwErrors.swSelectionFailed)

        lrm = get_attr_or_call(study, "LoadsAndRestraintsManager")
        err_var = byref_int(0)
        pre = int(get_attr_or_call(lrm, "Count") or 0)
        try:
            if lt == "convection":
                obj = lrm.AddConvection(flist, err_var)
                begin, end = "ConvectionBeginEdit", "ConvectionEndEdit"
            elif lt == "temperature":
                obj = lrm.AddTemperature(flist, err_var)
                begin, end = "TemperatureBeginEdit", "TemperatureEndEdit"
            elif lt == "heat_flux":
                obj = lrm.AddHeatFlux(flist, err_var)
                begin, end = "HeatFluxBeginEdit", "HeatFluxEndEdit"
            elif lt == "radiation":
                obj = lrm.AddRadiation(0, flist, err_var)  # 0 = surface to ambient
                begin, end = "RadiationBeginEdit", "RadiationEndEdit"
            else:
                obj = lrm.AddHeatPower(flist, err_var)
                begin, end = "HeatPowerBeginEdit", "HeatPowerEndEdit"
            if isinstance(obj, tuple):
                obj, code = obj[0], obj[1]
            else:
                code = getattr(err_var, "value", 0)
            if obj is None or code:
                return self._result(False, f"Add {lt} failed (error {code}).", SwErrors.swSimulationError,
                                    {"faces": summary})
            get_attr_or_call(obj, begin)
            if lt == "convection":
                obj.Unit = UNIT_SI
                obj.ConvectionCoefficient = float(value)
                obj.BulkAmbientTemperature = float(bulk_temperature_c) + 273.15
            elif lt == "temperature":
                obj.Unit = TEMP_UNIT_KELVIN
                obj.TemperatureType = 1  # fixed
                obj.TemperatureValue = float(value) + 273.15
            elif lt == "heat_flux":
                obj.Unit = UNIT_SI
                obj.HFValue = float(value)
            elif lt == "radiation":
                obj.Unit = UNIT_SI
                obj.Emmisivity = float(value)
                obj.AmbientTemperature = float(bulk_temperature_c) + 273.15
                try:
                    obj.ViewFactor = 1.0
                except Exception:
                    pass
            else:
                obj.Unit = UNIT_SI
                obj.HPValue = float(value)
            end_code = get_attr_or_call(obj, end)
        except Exception as e:
            logger.error(f"add_thermal_load error: {e}")
            return self._result(False, f"add_thermal_load error: {e}", SwErrors.swSimulationError)
        post = int(get_attr_or_call(lrm, "Count") or 0)
        ok = post > pre and not end_code
        return self._result(
            ok,
            f"{lt} on {summary['face_count']} face(s), {summary['area_m2']} m²" + ("" if ok else f" (end-edit code {end_code})"),
            SwErrors.swSuccess if ok else SwErrors.swSimulationError,
            {"load_type": lt, "value": value, "bulk_temperature_c": bulk_temperature_c,
             "faces": summary, "loads_and_restraints_count": post, "study_name": study.Name},
        )


    # ------------------------------------------------------------------ zone classification
    @staticmethod
    def _box_contains(box, p, pad=0.0) -> bool:
        return all(box[i] - pad <= p[i] <= box[i + 3] + pad for i in range(3))

    @staticmethod
    def _in_region(p_mm, region) -> bool:
        """region: one {x:[a,b], y:[a,b], z:[a,b]} box or a list of them (union); a missing axis is unbounded."""
        boxes = region if isinstance(region, list) else [region]
        for bx in boxes:
            if all(not bx.get(k) or float(bx[k][0]) <= p_mm[i] <= float(bx[k][1])
                   for i, k in enumerate(("x", "y", "z"))):
                return True
        return False

    @staticmethod
    def _face_samples(face, max_samples: int = 8):
        """[(point_m, outward_normal, area_m2)] from the face tessellation, largest triangles first."""
        tri = [float(v) for v in _seq(get_attr_or_call(face, "GetTessTriangles", True))]
        nrm = [float(v) for v in _seq(get_attr_or_call(face, "GetTessNorms"))]
        out = []
        for t in range(len(tri) // 9):
            a, b, c = tri[9 * t:9 * t + 3], tri[9 * t + 3:9 * t + 6], tri[9 * t + 6:9 * t + 9]
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            cr = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            area = 0.5 * math.sqrt(sum(x * x for x in cr))
            if area <= 0:
                continue
            cen = [(a[i] + b[i] + c[i]) / 3.0 for i in range(3)]
            if len(nrm) >= 9 * t + 9:
                n = [(nrm[9 * t + i] + nrm[9 * t + 3 + i] + nrm[9 * t + 6 + i]) / 3.0 for i in range(3)]
            else:
                n = [x / (2 * area) for x in cr]
            ln = math.sqrt(sum(x * x for x in n)) or 1.0
            out.append((cen, [x / ln for x in n], area))
        out.sort(key=lambda s: -s[2])
        return out[:max_samples]

    def _classify_zones(self, doc, zones, default, probe_mm, contact_tol_mm, exclude_bodies, max_samples):
        """Shared by apply_thermal_zones and get_thermal_results: (buckets, report, names_order, default_name) or error str."""
        bodies = self._thermal_bodies(doc)
        if not bodies:
            return "No solid bodies in the active document."
        excl = [str(e).lower() for e in (exclude_bodies or [])]
        info = []
        for b in bodies:
            flist = []
            for f in _seq(get_attr_or_call(b, "GetFaces")):
                try:
                    bx = [float(v) for v in _seq(get_attr_or_call(f, "GetBox"))[:6]]
                except Exception:
                    bx = None
                flist.append((f, bx))
            info.append((b, self._body_name(b), flist))
        tol = contact_tol_mm / 1000.0
        probe = probe_mm / 1000.0
        names_order = [z.get("name") or f"zone{i + 1}" for i, z in enumerate(zones)]
        dname = (default.get("name") or "default") if default else None
        buckets: Dict[str, Dict[str, Any]] = {}
        for nm in names_order + ([dname] if dname else []) + ["(adiabatic)"]:
            buckets.setdefault(nm, {"faces": [], "area_m2": 0.0, "bodies": {}, "list": []})
        contact_area = 0.0
        mixed = []
        for bi, (b, bname, flist) in enumerate(info):
            if any(e in bname.lower() for e in excl):
                continue
            for f, fbox in flist:
                try:
                    farea = float(get_attr_or_call(f, "GetArea"))
                    samples = self._face_samples(f, max_samples)
                except Exception:
                    samples = []
                if not samples:
                    continue
                votes: Dict[str, float] = {}
                for p, n, a in samples:
                    touching = False
                    for bj, (_, _, other) in enumerate(info):
                        if bj == bi:
                            continue
                        for g, gbox in other:
                            if gbox and not self._box_contains(gbox, p, tol):
                                continue
                            try:
                                cp = _seq(g.GetClosestPointOn(p[0], p[1], p[2]))
                                if math.dist(cp[:3], p) <= tol:
                                    touching = True
                                    break
                            except Exception:
                                continue
                        if touching:
                            break
                    if touching:
                        key = "(contact)"
                    else:
                        q = [(p[i] + n[i] * probe) * 1000.0 for i in range(3)]
                        key = next((zn for zn, z in zip(names_order, zones) if self._in_region(q, z["region"])), None)
                        if key is None:
                            key = dname or "(adiabatic)"
                    votes[key] = votes.get(key, 0.0) + a
                tot = sum(votes.values()) or 1.0
                win = max(votes, key=votes.get)
                if votes[win] / tot < 0.8:
                    c = self._face_box_centre_mm(f)
                    mixed.append({"body": bname, "centre_mm": [round(v, 1) for v in (c or [])],
                                  "area_mm2": round(farea * 1e6, 1),
                                  "split": {k: round(v / tot, 2) for k, v in votes.items()}, "assigned": win})
                if win == "(contact)":
                    contact_area += farea
                    continue
                bk = buckets[win]
                bk["faces"].append(f)
                bk.setdefault("samples", []).append([pt for pt, _, _ in samples])
                bk.setdefault("face_body", []).append((bname, farea))
                bk["area_m2"] += farea
                bk["bodies"][bname] = bk["bodies"].get(bname, 0.0) + farea
                if win == "(adiabatic)":
                    c = self._face_box_centre_mm(f)
                    bk["list"].append({"body": bname, "centre_mm": [round(v, 1) for v in (c or [])],
                                       "area_mm2": round(farea * 1e6, 1)})
        report = {}
        for k, bk in buckets.items():
            report[k] = {"face_count": len(bk["faces"]), "area_m2": round(bk["area_m2"], 6),
                         "area_by_body_m2": {n: round(v, 6) for n, v in bk["bodies"].items()}}
            if k == "(adiabatic)" and bk["list"]:
                report[k]["faces"] = bk["list"][:200]
        data = {"zones": report, "contact_area_m2": round(contact_area, 6), "mixed_faces": mixed[:100],
                "mixed_face_count": len(mixed), "probe_mm": probe_mm, "contact_tol_mm": contact_tol_mm}
        return buckets, data, names_order, dname

    def apply_thermal_zones(
        self,
        zones: Optional[List[Dict[str, Any]]] = None,
        default: Optional[Dict[str, Any]] = None,
        probe_mm: float = 2.0,
        contact_tol_mm: float = 0.05,
        exclude_bodies: Optional[List[str]] = None,
        dry_run: bool = False,
        study_name: Optional[str] = None,
        max_samples: int = 8,
    ) -> Dict[str, Any]:
        """
        Convection on every EXPOSED face of the model, zone by zone.

        A face is exposed when it does not lie against another body (sampled on its tessellation,
        contact tolerance contact_tol_mm). Each exposed face goes to the first zone whose region
        contains the point probe_mm outside the face (along its outward normal); faces matching no
        zone go to `default` (e.g. room air) or, without one, stay adiabatic and are listed.
        zones: [{"name", "h" (W/m²K), "t_c" (°C), "region": box or [boxes] ({x/y/z: [min, max]} mm)}]
        default: {"name", "h", "t_c"}. dry_run=true only classifies and reports (no study needed).
        """
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            zones = list(zones or [])
            for z in zones:
                if "region" not in z or z.get("h") is None or z.get("t_c") is None:
                    return self._result(False, f"zone {z.get('name')} needs region, h and t_c.",
                                        SwErrors.swInvalidParameters)
            if default is not None and (default.get("h") is None or default.get("t_c") is None):
                return self._result(False, "default needs h and t_c.", SwErrors.swInvalidParameters)
            r = self._classify_zones(doc, zones, default, probe_mm, contact_tol_mm, exclude_bodies, max_samples)
            if isinstance(r, str):
                return self._result(False, r, SwErrors.swInvalidParameters)
            buckets, data, names_order, dname = r
            if dry_run:
                return self._result(True, "Zones classified (dry run, no loads added).", SwErrors.swSuccess, data)
            doc, study, err = self._thermal_study(study_name)
            if err:
                return err
            lrm = get_attr_or_call(study, "LoadsAndRestraintsManager")
            made = []
            specs = list(zip(names_order, zones)) + ([(dname, default)] if default else [])
            for zn, z in specs:
                fl = buckets[zn]["faces"]
                if not fl:
                    continue
                ev = byref_int(0)
                obj = lrm.AddConvection(fl, ev)
                if isinstance(obj, tuple):
                    obj, code = obj[0], obj[1]
                else:
                    code = getattr(ev, "value", 0)
                if obj is None or code:
                    return self._result(False, f"AddConvection failed for zone '{zn}' (error {code}).",
                                        SwErrors.swSimulationError, data)
                get_attr_or_call(obj, "ConvectionBeginEdit")
                obj.Unit = UNIT_SI
                obj.ConvectionCoefficient = float(z["h"])
                obj.BulkAmbientTemperature = float(z["t_c"]) + 273.15
                end_code = get_attr_or_call(obj, "ConvectionEndEdit")
                made.append({"zone": zn, "h": z["h"], "t_c": z["t_c"], "faces": len(fl),
                             "area_m2": round(buckets[zn]["area_m2"], 6), "end_code": end_code})
            data["loads"] = made
            data["study_name"] = study.Name
            bad = [m for m in made if m["end_code"]]
            return self._result(not bad, f"{len(made)} convection load(s) added by zone" +
                                (f"; end-edit errors on {[m['zone'] for m in bad]}" if bad else ""),
                                SwErrors.swSimulationError if bad else SwErrors.swSuccess, data)
        except Exception as e:
            logger.error(f"apply_thermal_zones error: {e}")
            return self._result(False, f"apply_thermal_zones error: {e}", SwErrors.swGeneralError)


    # ------------------------------------------------------------------ face splitting
    def _base_planes(self, doc) -> List[Any]:
        """The three default reference planes in tree order (Front = XY, Top = XZ, Right = YZ)."""
        planes = []
        feat = get_attr_or_call(doc, "FirstFeature")
        while feat is not None and len(planes) < 3:
            try:
                if str(get_attr_or_call(feat, "GetTypeName2")) == "RefPlane":
                    planes.append(feat)
            except Exception:
                pass
            feat = get_attr_or_call(feat, "GetNextFeature")
        return planes

    def _total_face_count(self, doc) -> int:
        return sum(len(_seq(get_attr_or_call(b, "GetFaces"))) for b in self._thermal_bodies(doc))

    def _faces_across(self, doc, axis_i: int, at_m: float, bodies) -> List[tuple]:
        """[(key, face)] of the faces that really cross the plane. GetBox is loose on curved faces, and one face
        that does not cross made SolidWorks refuse the split of all the others, so the tessellation decides."""
        out = []
        for b in self._thermal_bodies(doc):
            nm = self._body_name(b)
            if bodies and not any(str(s).lower() in nm.lower() for s in bodies):
                continue
            for f in _seq(get_attr_or_call(b, "GetFaces")):
                try:
                    bx = [float(v) for v in _seq(get_attr_or_call(f, "GetBox"))[:6]]
                    if not (bx[axis_i] < at_m - 1e-5 and bx[axis_i + 3] > at_m + 1e-5):
                        continue
                    tri = _seq(get_attr_or_call(f, "GetTessTriangles", True))[axis_i::3]
                    if tri and not (min(tri) < at_m - 1e-6 and max(tri) > at_m + 1e-6):
                        continue
                    area = float(get_attr_or_call(f, "GetArea"))
                except Exception:
                    continue
                out.append((tuple(round(v * 1e6) for v in bx) + (round(area * 1e10),), f))
        return out

    def _split_at_plane(self, doc, sm, fm, plane, axis_i: int, at_m: float, bodies, deadline: float) -> tuple:
        """Split every face crossing the plane: all at once, and when SolidWorks refuses, in halves down to
        single faces so one bad face does not stop the rest. -> (features, refused face boxes in mm, faces crossing)"""
        feats, refused = [], []
        first = self._faces_across(doc, axis_i, at_m, bodies)

        def attempt(faces) -> bool:
            doc.ClearSelection2(True)
            plane.Select2(False, 16)
            sd = get_attr_or_call(sm, "CreateSelectData")
            sd.Mark = 32
            for f in faces:
                f.Select4(True, sd)
            try:
                feat = fm.InsertSplitLineIntersect(0)
            except Exception as ex:
                logger.debug(f"InsertSplitLineIntersect: {ex}")
                feat = None
            if feat is not None:
                feats.append(feat)
            return feat is not None

        def work(keys):
            # Face pointers go stale after each split: look the faces up again by their key.
            want = set(keys)
            now = [(k, f) for k, f in self._faces_across(doc, axis_i, at_m, bodies) if k in want] if feats else \
                  [(k, f) for k, f in first if k in want]
            if not now:
                return
            if time.monotonic() < deadline and attempt([f for _, f in now]):
                return
            if len(now) == 1 or time.monotonic() >= deadline:
                refused.extend([round(v / 1000.0, 3) for v in k[:6]] for k, _ in now)
                return
            ks = [k for k, _ in now]
            work(ks[:len(ks) // 2])
            work(ks[len(ks) // 2:])

        if first:
            work([k for k, _ in first])
        return feats, refused, len(first)

    def split_faces_at_planes(
        self,
        cuts: Optional[List[Dict[str, Any]]] = None,
        bodies: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Split the faces of the active part where planes x/y/z = const cross them (intersection split
        lines), so a face that spans two thermal zones becomes two faces. The bodies themselves stay
        whole (conduction is unchanged).
        cuts: [{"axis": "x"|"y"|"z", "at": mm}, ...]; bodies: body-name substrings (default: all).
        """
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if int(get_attr_or_call(doc, "GetType")) != 1:
                return self._result(False, "split_faces_at_planes needs a part document.", SwErrors.swInvalidDocumentType)
            planes = self._base_planes(doc)
            if len(planes) < 3:
                return self._result(False, "Could not find the three default planes.", SwErrors.swGeneralError)
            base = {"z": planes[0], "y": planes[1], "x": planes[2]}
            fm = get_attr_or_call(doc, "FeatureManager")
            sm = get_attr_or_call(doc, "SelectionManager")
            results = []
            deadline = time.monotonic() + 240.0  # stay inside the 300 s tool limit

            def body_key(b):
                bx = [round(float(v) * 1000.0, 1) for v in _seq(get_attr_or_call(b, "GetBodyBox"))[:6]]
                return tuple(bx)

            names_before = {}
            for b in self._thermal_bodies(doc):
                names_before.setdefault(body_key(b), self._body_name(b))
            for cut in cuts or []:
                ax = str(cut.get("axis", "")).lower()
                if ax not in base or cut.get("at") is None:
                    return self._result(False, f"Bad cut {cut}: need axis x/y/z and at (mm).", SwErrors.swInvalidParameters)
                at_m = float(cut["at"]) / 1000.0
                before = self._total_face_count(doc)
                doc.ClearSelection2(True)
                base[ax].Select2(False, 0)
                opts = 8 | (256 if at_m < 0 else 0)  # distance (+ flip)
                plane = fm.InsertRefPlane(opts, abs(at_m), 0, 0.0, 0, 0.0) if abs(at_m) > 1e-9 else base[ax]
                if plane is None:
                    return self._result(False, f"Could not create the plane {ax} = {cut['at']} mm.", SwErrors.swGeneralError)
                axis_i = {"x": 0, "y": 1, "z": 2}[ax]
                feats, refused, crossing = self._split_at_plane(doc, sm, fm, plane, axis_i, at_m, bodies, deadline)
                tried = []
                if not crossing:
                    tried.append("nothing to split: no face crosses this plane")
                elif refused:
                    tried.append(f"SolidWorks refused to split {len(refused)} of {crossing} faces")
                feat = feats[0] if feats else None
                if feat is None and abs(at_m) > 1e-9:
                    # Leave no unused plane behind.
                    doc.ClearSelection2(True)
                    plane.Select2(False, 0)
                    doc.Extension.DeleteSelection2(0)
                    plane = None
                doc.ClearSelection2(True)
                get_attr_or_call(doc, "EditRebuild3")
                after = self._total_face_count(doc)
                if plane is not None:
                    try:
                        plane.Visible = False
                    except Exception:
                        pass
                results.append({"axis": ax, "at_mm": cut["at"],
                                "split_feature": str(get_attr_or_call(feat, "Name")) if feat else None,
                                "split_features": [str(get_attr_or_call(x, "Name")) for x in feats],
                                "faces_crossing": crossing, "faces_refused": refused,
                                "faces_before": before, "faces_after": after,
                                "problem": "; ".join(tried) or None})
            # Split lines rename the bodies they touch; give every body its old name back.
            renamed = 0
            try:
                doc.ForceRebuild3(False)
            except Exception:
                pass
            for b in self._thermal_bodies(doc):
                old = names_before.get(body_key(b))
                if old and self._body_name(b) != old:
                    try:
                        ole = b._oleobj_
                        ole.Invoke(ole.GetIDsOfNames("Name"), 0, pythoncom.DISPATCH_PROPERTYPUT, False, old)
                        renamed += 1
                    except Exception:
                        pass
            still = [self._body_name(b) for b in self._thermal_bodies(doc)
                     if names_before.get(body_key(b)) and self._body_name(b) != names_before.get(body_key(b))]
            for r in results:
                r["bodies_renamed_back"] = renamed
                r["bodies_not_renamed"] = still
            ok = not any(r["faces_refused"] for r in results)
            idle = [f"{r['axis']}={r['at_mm']}" for r in results if not r["faces_crossing"]]
            bad = [f"{r['axis']}={r['at_mm']}: {r['problem']}" for r in results if r["faces_refused"]]
            return self._result(ok, f"{sum(1 for r in results if r['split_feature'])} of {len(results)} split(s) made; "
                                    f"faces {results[0]['faces_before'] if results else 0} -> {results[-1]['faces_after'] if results else 0}"
                                    + (f". No face crosses {', '.join(idle)}" if idle else "")
                                    + (f". {'; '.join(bad)}" if bad else ""),
                                SwErrors.swSuccess if ok else SwErrors.swGeneralError, {"cuts": results})
        except Exception as e:
            import traceback
            logger.error(f"split_faces_at_planes error: {e}")
            return self._result(False, f"split_faces_at_planes error: {e} @ {[(f.lineno, f.line) for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith('thermal.py')]}", SwErrors.swGeneralError)

    # ------------------------------------------------------------------ materials
    @staticmethod
    def _part_body_names_for_feature(doc: Any, feature_name: str) -> List[str]:
        """Current names of the part's solid bodies that the named feature created or modified."""
        out = []
        low = str(feature_name).strip().lower()
        try:
            for b in _seq(get_attr_or_call(doc, "GetBodies2", 0, False)):
                feats = _seq(get_attr_or_call(b, "GetFeatures"))
                if any(str(get_attr_or_call(f, "Name")).lower() == low for f in feats):
                    out.append(str(get_attr_or_call(b, "Name")))
        except Exception as e:
            logger.debug(f"body history lookup failed: {e}")
        return out

    def set_study_body_materials(
        self,
        assignments: Optional[List[Dict[str, Any]]] = None,
        study_name: Optional[str] = None,
        database_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Material per simulation body. Each assignment:
          {"body": name or "*", "material": library material name,
           "properties": {"KX": W/m·K, "DENS": kg/m³, "C": J/kg·K}}   (properties optional; they override the library values)
        Reports the thermal conductivity read back from every body, and fails if any body ends up without one.
        """
        doc, err = self._validate_doc_for_simulation()
        if err:
            return err
        ok, msg, study = self._get_active_study(study_name)
        if not ok or not study:
            return self._result(False, msg, SwErrors.swSimulationError)
        mat_db = resolve_materials_db(self.app, database_path=database_path)
        sm = get_attr_or_call(study, "SolidManager")
        ev = byref_int(0)
        sim_bodies = []
        for i in range(int(get_attr_or_call(sm, "ComponentCount") or 0)):
            comp = sm.GetComponentAt(i, ev)
            comp = comp[0] if isinstance(comp, tuple) else comp
            for j in range(int(get_attr_or_call(comp, "SolidBodyCount") or 0)):
                b = comp.GetSolidBodyAt(j, ev)
                b = b[0] if isinstance(b, tuple) else b
                if b is not None:
                    sim_bodies.append(b)
        names = [str(get_attr_or_call(b, "SolidBodyName")) for b in sim_bodies]
        applied = []
        for a in assignments or []:
            target = str(a.get("body") or "*")
            low = target.lower()
            idx = [k for k, n in enumerate(names) if target == "*" or n.lower() == low]
            if not idx:
                idx = [k for k, n in enumerate(names) if low in n.lower()]
            if not idx:
                # Bodies are renamed by later features (split lines, combines): 'Boss-Extrude1' from
                # list_topology becomes 'SolidBody 1(Split Line1[1])' in the study. Find the part body
                # whose history contains that feature and match its current name.
                current = self._part_body_names_for_feature(doc, target)
                idx = [k for k, n in enumerate(names) if any(f"({c.lower()})" in n.lower() for c in current)]
            if not idx:
                return self._result(False, f"No simulation body matches '{target}' (have: {names}).",
                                    SwErrors.swSelectionFailed)
            for k in idx:
                b = sim_bodies[k]
                if a.get("material"):
                    r = b.SetLibraryMaterial(mat_db, str(a["material"]))
                    if r is False or r == 0:
                        return self._result(False, f"Material '{a['material']}' not found in {mat_db}.",
                                            SwErrors.swSimulationError)
                props = a.get("properties") or {}
                if props:
                    mat = get_attr_or_call(b, "GetSolidBodyMaterial")
                    mat.MaterialUnits = UNIT_SI
                    for pname, pval in props.items():
                        mat.SetPropertyByName(str(pname), float(pval), 0)
                    b.SetSolidBodyMaterial(mat)
                applied.append(names[k])
        report, missing = [], []
        for n, b in zip(names, sim_bodies):
            entry = {"body": n}
            try:
                mat = get_attr_or_call(b, "GetSolidBodyMaterial")
                entry["material"] = str(get_attr_or_call(mat, "MaterialName"))
                for pname in ("KX", "DENS", "C"):
                    v = mat.GetPropertyByName(UNIT_SI, pname, byref_bool(False))
                    v = v[0] if isinstance(v, tuple) else v
                    entry[pname] = round(float(v), 6) if v is not None else None
            except Exception as e:
                entry["error"] = str(e)
            if not entry.get("KX"):
                missing.append(n)
            report.append(entry)
        ok = not missing
        return self._result(
            ok,
            f"Materials set on {len(set(applied))} body(ies)" + ("" if ok else f"; no thermal conductivity on {missing}"),
            SwErrors.swSuccess if ok else SwErrors.swSimulationError,
            {"bodies": report, "study_name": study.Name},
        )

    # ------------------------------------------------------------------ results
    def get_thermal_results(
        self,
        face_sets: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        points: Optional[List[List[float]]] = None,
        study_name: Optional[str] = None,
        zones: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Results of a solved thermal study: min/max temperature (°C) and max heat flux (W/m²) over the model,
        heat flow (W) through each named face set, and the temperature at probe points (mm).
        zones: the same {zones, default, probe_mm, contact_tol_mm, exclude_bodies} given to apply_thermal_zones;
        reports per zone the heat flow (W, + = into the model) and the min/max surface temperature at the
        tessellation sample points (with the coldest point), e.g. for a dew-point check.
        """
        doc, study, err = self._thermal_study(study_name)
        if err:
            return err
        res = get_attr_or_call(study, "Results")
        if res is None:
            return self._result(False, "No results: run the study first.", SwErrors.swSimulationError)
        sname = str(study.Name)
        out: Dict[str, Any] = {"study_name": sname}
        nd = _null_dispatch()
        try:
            t = _seq(res.GetMinMaxThermal(THERMAL_COMP["temperature"], 1, nd, TEMP_UNIT_KELVIN, byref_int(0)))
            if len(t) >= 4:
                out["temperature_c"] = {"min": round(float(t[1]) - 273.15, 3), "max": round(float(t[3]) - 273.15, 3),
                                        "min_node": int(t[0]), "max_node": int(t[2])}
            q = _seq(res.GetMinMaxThermal(THERMAL_COMP["heat_flux"], 1, nd, UNIT_SI, byref_int(0)))
            if len(q) >= 4:
                out["heat_flux_w_m2"] = {"min": round(float(q[1]), 4), "max": round(float(q[3]), 4)}
        except Exception as e:
            out["minmax_error"] = str(e)
        if face_sets:
            flows = {}
            for name, specs in face_sets.items():
                flist, summary, ferr = self._resolve_face_specs(doc, specs)
                if ferr:
                    return self._result(False, f"face set '{name}': {ferr}", SwErrors.swSelectionFailed)
                try:
                    hp = [float(v) for v in _seq(res.GetHeatPowerOrEnergy(False, flist, UNIT_SI, 1, 1, byref_int(0)))]
                    # Verified on a slab with a hand value (MCP-074): [into the solid, out of the solid, net (+ = into the solid), ...]
                    entry = {"area_m2": summary["area_m2"], "faces": summary["face_count"], "raw": [round(v, 6) for v in hp]}
                    if len(hp) >= 3:
                        entry.update({"in_w": round(hp[0], 6), "out_w": round(hp[1], 6), "net_into_solid_w": round(hp[2], 6)})
                    flows[name] = entry
                except Exception as e:
                    flows[name] = {"error": str(e), "area_m2": summary["area_m2"]}
            out["face_sets"] = flows
        if zones:
            r = self._classify_zones(doc, list(zones.get("zones") or []), zones.get("default"),
                                     float(zones.get("probe_mm", 2.0)), float(zones.get("contact_tol_mm", 0.05)),
                                     zones.get("exclude_bodies"), int(zones.get("max_samples", 8)))
            if isinstance(r, str):
                return self._result(False, r, SwErrors.swInvalidParameters)
            buckets = r[0]
            zout = {}
            for zn, bk in buckets.items():
                if not bk["faces"]:
                    continue
                entry = {"faces": len(bk["faces"]), "area_m2": round(bk["area_m2"], 6)}
                # Chunked: one GetHeatPowerOrEnergy call over ~370 faces of a 1.6 M-element model crashed
                # SolidWorks (RPC server unavailable, MCP-075); in/out/net add up over disjoint face sets.
                chunk = max(1, int(zones.get("flow_chunk", 25)))
                tot = [0.0, 0.0, 0.0]
                try:
                    for c0 in range(0, len(bk["faces"]), chunk):
                        hp = [float(v) for v in _seq(res.GetHeatPowerOrEnergy(False, bk["faces"][c0:c0 + chunk],
                                                                              UNIT_SI, 1, 1, byref_int(0)))]
                        for k in range(min(3, len(hp))):
                            tot[k] += hp[k]
                    entry.update({"in_w": round(tot[0], 4), "out_w": round(tot[1], 4), "net_into_model_w": round(tot[2], 4)})
                except Exception as e:
                    entry["flow_error"] = str(e)
                per_face = int(zones.get("temp_samples_per_face", 2))
                pts, owner = [], []
                for fi, face_pts in enumerate(bk.get("samples", [])):
                    for pt in face_pts[:per_face]:
                        pts.append(pt)
                        owner.append(fi)
                if per_face <= 0:
                    pts = []
                if pts:
                    try:
                        temps = []
                        for c0 in range(0, len(pts), 100):
                            part = pts[c0:c0 + 100]
                            flat = [c for pt in part for c in pt[:3]]
                            vals = _seq(res.GetThermalValuesAtPoints(THERMAL_COMP["temperature"], 1, nd, flat,
                                                                     TEMP_UNIT_KELVIN, byref_int(0)))
                            temps += [float(vals[2 * k + 1]) - 273.15 for k in range(min(len(part), len(vals) // 2))]
                        if temps:
                            kmin = min(range(len(temps)), key=temps.__getitem__)
                            entry["surface_temp_c"] = {"min": round(temps[kmin], 3), "max": round(max(temps), 3),
                                                       "coldest_point_mm": [round(c * 1000.0, 1) for c in pts[kmin][:3]],
                                                       "samples": len(temps)}
                            # Dew-point / cold-spot check: faces of this zone with a sample below the threshold
                            # (zones.cold_below_c: a number, or {zone: number}).
                            thr = zones.get("cold_below_c")
                            if isinstance(thr, dict):
                                thr = thr.get(zn)
                            if thr is not None:
                                fmin: Dict[int, float] = {}
                                for k, tv in enumerate(temps):
                                    fi = owner[k]
                                    fmin[fi] = min(fmin.get(fi, tv), tv)
                                cold = []
                                fb = bk.get("face_body", [])
                                for fi, tv in fmin.items():
                                    if tv < float(thr):
                                        c = self._face_box_centre_mm(bk["faces"][fi])
                                        bname, farea = fb[fi] if fi < len(fb) else ("?", 0.0)
                                        cold.append({"body": bname, "centre_mm": [round(v, 1) for v in (c or [])],
                                                     "area_mm2": round(farea * 1e6, 1), "t_min_c": round(tv, 2)})
                                cold.sort(key=lambda e: e["t_min_c"])
                                entry["below_threshold"] = {"threshold_c": float(thr), "faces": len(cold),
                                                            "area_mm2": round(sum(e["area_mm2"] for e in cold), 1),
                                                            "list": cold[:40]}
                    except Exception as e:
                        entry["temp_error"] = str(e)
                zout[zn] = entry
            out["zones"] = zout
        if points:
            flat = []
            for p in points:
                flat.extend(float(v) / 1000.0 for v in p[:3])
            try:
                vals = _seq(res.GetThermalValuesAtPoints(THERMAL_COMP["temperature"], 1, nd, flat, TEMP_UNIT_KELVIN,
                                                         byref_int(0)))
                # (node, value in K) pairs, one per point: the value of the nearest node (MCP-074)
                out["probes"] = [{"point_mm": p, "node": int(vals[2 * k]), "temperature_c": round(float(vals[2 * k + 1]) - 273.15, 3)}
                                 for k, p in enumerate(points) if 2 * k + 1 < len(vals)]
            except Exception as e:
                out["probes_error"] = str(e)
        return self._result(True, f"Thermal results of '{sname}'", SwErrors.swSuccess, out)

    def show_thermal_plot(
        self,
        component: str = "temperature",
        filepath: Optional[str] = None,
        view_name: str = "*Isometric",
        study_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create and show a temperature (°C) or heat-flux (W/m²) plot of a solved thermal study, optionally capture it."""
        doc, study, err = self._thermal_study(study_name)
        if err:
            return err
        comp = THERMAL_COMP.get((component or "").strip().lower())
        if comp is None:
            return self._result(False, f"component must be one of {sorted(THERMAL_COMP)}", SwErrors.swInvalidParameters)
        res = get_attr_or_call(study, "Results")
        if res is None:
            return self._result(False, "No results: run the study first.", SwErrors.swSimulationError)
        unit = TEMP_UNIT_CELSIUS if comp == 0 else UNIT_SI
        try:
            plot = res.CreatePlot(5, comp, unit, False, byref_int(0))  # swResultThermal
            plot = plot[0] if isinstance(plot, tuple) else plot
            if plot is None:
                return self._result(False, "CreatePlot returned nothing.", SwErrors.swSimulationError)
            get_attr_or_call(plot, "ActivatePlot")
            name = None
            try:
                name = str(get_attr_or_call(plot, "GetPlotName", ""))
            except Exception:
                pass
        except Exception as e:
            return self._result(False, f"show_thermal_plot error: {e}", SwErrors.swSimulationError)
        data: Dict[str, Any] = {"study_name": study.Name, "component": component, "plot": name}
        if filepath:
            cap = self.capture_viewport(filepath=filepath, view_name=view_name)
            data["capture"] = cap.get("data") if isinstance(cap, dict) else cap
            if isinstance(cap, dict) and not cap.get("success"):
                return self._result(False, f"Plot shown but capture failed: {cap.get('message')}", SwErrors.swGeneralError, data)
        return self._result(True, f"{component} plot shown" + (f" and captured to {filepath}" if filepath else ""),
                            SwErrors.swSuccess, data)
