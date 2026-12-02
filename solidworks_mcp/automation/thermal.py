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
        """
        doc, study, err = self._thermal_study(study_name)
        if err:
            return err
        lt = (load_type or "").strip().lower()
        if lt not in ("convection", "temperature", "heat_flux", "heat_power"):
            return self._result(False, f"Unknown load_type '{load_type}' (convection, temperature, heat_flux, heat_power).",
                                SwErrors.swInvalidParameters)
        if value is None:
            return self._result(False, "value is required.", SwErrors.swInvalidParameters)
        if lt == "convection" and bulk_temperature_c is None:
            return self._result(False, "convection needs bulk_temperature_c.", SwErrors.swInvalidParameters)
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

    # ------------------------------------------------------------------ materials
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
    ) -> Dict[str, Any]:
        """
        Results of a solved thermal study: min/max temperature (°C) and max heat flux (W/m²) over the model,
        heat flow (W) through each named face set, and the temperature at probe points (mm).
        """
        doc, study, err = self._thermal_study(study_name)
        if err:
            return err
        res = get_attr_or_call(study, "Results")
        if res is None:
            return self._result(False, "No results: run the study first.", SwErrors.swSimulationError)
        out: Dict[str, Any] = {"study_name": study.Name}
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
        return self._result(True, f"Thermal results of '{study.Name}'", SwErrors.swSuccess, out)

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
