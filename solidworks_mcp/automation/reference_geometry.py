"""
Reference planes, measurement and sheet-metal flat-pattern export
-----------------------------------------------------------------
Model references are given the same way everywhere:
  {"face": [x, y, z]} / {"edge": [x, y, z]} / {"vertex": [x, y, z]}  the entity at that world point
  {"plane": "Front"}   a standard or named reference plane
  {"feature": "Axis1"} any named feature (reference plane, axis, sketch, ...)
"""

import logging
import math
import os
import traceback
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import com_out, get_attr_or_call, null_dispatch

logger = logging.getLogger(__name__)

# swRefPlaneReferenceConstraints_e
_RP_PARALLEL, _RP_PERPENDICULAR, _RP_COINCIDENT, _RP_DISTANCE, _RP_ANGLE, _RP_MIDPLANE, _RP_FLIP = 1, 2, 4, 8, 16, 128, 256

REF_KINDS = ("face", "edge", "vertex", "plane", "feature")


class ReferenceGeometryOperations:
    """Mixin: create_reference_plane, measure_entities, export_flat_pattern_dxf."""

    def _select_model_refs(self, refs: List[Any], unit: Optional[str], marks: Optional[List[int]] = None) -> Optional[Dict]:
        """Select model references (append, with marks). Returns an error result or None."""
        doc, err = self.get_active_doc()
        if err:
            return err
        doc.ClearSelection2(True)
        for i, ref in enumerate(refs):
            if not isinstance(ref, dict) or len(ref) != 1 or next(iter(ref)) not in REF_KINDS:
                return self._result(False, f"reference {i + 1} must be one of {{face|edge|vertex: [x, y, z]}}, "
                                           f"{{plane: name}} or {{feature: name}}; got {ref!r}", SwErrors.swInvalidParameter)
            kind, val = next(iter(ref.items()))
            mark = marks[i] if marks else 0
            if kind in ("face", "edge", "vertex"):
                if not isinstance(val, (list, tuple)) or len(val) != 3:
                    return self._result(False, f"{kind} needs a world point [x, y, z]", SwErrors.swInvalidParameter)
                # SelectByID2 casts a ray along the view direction: it misses edges on silhouettes and
                # takes the first face the ray hits, not the face the point lies on. Pick the nearest
                # topology instead (part bodies; in an assembly fall back to the ray pick).
                r = self._select_nearest_topology(doc, kind, [self._units.to_meters(float(v), unit) for v in val],
                                                  mark, append=i > 0)
                if not r.get("success") and r.get("no_bodies"):
                    r = self.select_entity(target_type=kind, point=list(val), unit=unit, mark=mark, append=i > 0)
            else:
                r = self.select_entity(target_type=kind, name=str(val), unit=unit, mark=mark, append=i > 0)
            if not r.get("success"):
                return self._result(False, f"Could not select reference {i + 1} {ref}: {r.get('message')}",
                                    SwErrors.swSelectionError)
        return None

    def _select_nearest_topology(self, doc: Any, kind: str, p_m: List[float], mark: int, append: bool) -> Dict:
        """Select the face/edge/vertex of a part body nearest to p_m (within 0.05 mm)."""
        best = None
        bodies = []
        try:
            if self.get_document_type(doc) == "Part":
                bodies = list(get_attr_or_call(doc, "GetBodies2", 0, True) or [])
                # Surface (sheet) bodies too, so surface faces/edges can be picked (surface tools).
                bodies += list(get_attr_or_call(doc, "GetBodies2", 1, True) or [])
        except Exception:
            bodies = []
        if not bodies:
            return {"success": False, "no_bodies": True, "message": "no part bodies"}
        getter = {"face": "GetFaces", "edge": "GetEdges", "vertex": "GetVertices"}[kind]
        for body in bodies:
            items = list(get_attr_or_call(body, getter) or [])
            for it in items:
                try:
                    if kind in ("face", "edge"):
                        q = list(get_attr_or_call(it, "GetClosestPointOn", p_m[0], p_m[1], p_m[2]))[:3]
                    else:
                        q = list(get_attr_or_call(it, "GetPoint"))[:3]
                    d = math.dist(q, p_m)
                    if best is None or d < best[0]:
                        best = (d, it)
                except Exception:
                    continue
        if best is None or best[0] > 5e-5:
            near = f" (nearest is {best[0] * 1000:.3f} mm away)" if best else ""
            return {"success": False, "message": f"no {kind} at that point{near}"}
        try:
            sd = get_attr_or_call(doc.SelectionManager, "CreateSelectData")
            sd.Mark = int(mark)
        except Exception:
            sd = null_dispatch()
        if not append:
            doc.ClearSelection2(True)
        ok = bool(best[1].Select4(bool(append), sd))
        return {"success": ok, "message": "selected" if ok else f"could not select the {kind}"}

    # ------------------------------------------------------------------ planes
    def create_reference_plane(self, mode: str = "offset", references: Optional[List[Any]] = None,
                               distance: float = 0.0, angle: float = 0.0, flip: bool = False,
                               name: Optional[str] = None, unit: Optional[str] = None) -> Dict:
        """
        mode 'offset': parallel to a plane/planar face at `distance`.
        mode 'angle': through an edge/axis (ref 2) at `angle` degrees to a plane/face (ref 1).
        mode 'midplane': midway between two parallel planes/faces.
        mode 'three_point': through three vertices/points (vertex refs).
        mode 'perpendicular': normal to an edge/curve (ref 1) through a vertex on it (ref 2).
        """
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if self.get_document_type(doc) not in ("Part", "Assembly"):
                return self._result(False, "create_reference_plane needs a part or assembly", SwErrors.swInvalidDocumentType)
            mode = str(mode or "offset").strip().lower()
            refs = list(references or [])
            need = {"offset": 1, "angle": 2, "midplane": 2, "three_point": 3, "perpendicular": 2}
            if mode not in need:
                return self._result(False, f"mode must be one of: {', '.join(need)}", SwErrors.swInvalidParameter)
            if len(refs) != need[mode]:
                return self._result(False, f"mode '{mode}' takes {need[mode]} reference(s), got {len(refs)}",
                                    SwErrors.swInvalidParameter)
            sel_err = self._select_model_refs(refs, unit, marks=list(range(len(refs))))
            if sel_err:
                return sel_err
            d_m = self._units.to_meters(float(distance or 0.0), unit)
            flipf = _RP_FLIP if flip else 0
            fm = doc.FeatureManager
            if mode == "offset":
                args = (_RP_DISTANCE | flipf, abs(d_m), 0, 0, 0, 0)
            elif mode == "angle":
                args = (_RP_ANGLE | flipf, math.radians(float(angle)), _RP_COINCIDENT, 0, 0, 0)
            elif mode == "midplane":
                args = (_RP_MIDPLANE, 0, _RP_MIDPLANE, 0, 0, 0)
            elif mode == "three_point":
                args = (_RP_COINCIDENT, 0, _RP_COINCIDENT, 0, _RP_COINCIDENT, 0)
            else:  # perpendicular to a curve at a point
                args = (_RP_PERPENDICULAR, 0, _RP_COINCIDENT, 0, 0, 0)
            plane = fm.InsertRefPlane(*args)
            doc.ClearSelection2(True)
            if plane is None:
                return self._result(False, f"SolidWorks did not create the {mode} plane from these references "
                                           "(check that they suit the mode, e.g. parallel faces for midplane).",
                                    SwErrors.swFeatureError)
            if name:
                try:
                    plane.Name = str(name)
                except Exception:
                    pass
            info = self._plane_frame(plane)
            data = {"feature_name": str(plane.Name), "mode": mode, **info}
            return self._result(True, f"Created reference plane '{plane.Name}' ({mode})"
                                + (f", normal {info.get('normal')}, through {info.get('origin_mm')} mm" if info else ""),
                                SwErrors.swSuccess, data)
        except Exception as e:
            logger.error(f"create_reference_plane error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"create_reference_plane error: {e}", SwErrors.swFeatureError)

    @staticmethod
    def _plane_frame(plane_feat: Any) -> Dict[str, Any]:
        """Origin (mm) and unit normal of a reference plane feature, from IRefPlane.Transform."""
        try:
            rp = get_attr_or_call(plane_feat, "GetSpecificFeature2")
            xf = get_attr_or_call(rp, "Transform")
            a = [float(v) for v in get_attr_or_call(xf, "ArrayData")]
            # Row-vector transform: the plane's local Z axis image is the third row of R.
            n = [a[6], a[7], a[8]]
            ln = math.sqrt(sum(c * c for c in n)) or 1.0
            return {"origin_mm": [round(a[9 + i] * 1000.0, 4) + 0.0 for i in range(3)],
                    "normal": [round(c / ln, 6) + 0.0 for c in n]}
        except Exception as e:
            logger.debug(f"plane frame unavailable: {e}")
            return {}

    # ------------------------------------------------------------------ measure
    def measure_entities(self, entities: Optional[List[Any]] = None, unit: Optional[str] = None) -> Dict:
        """IMeasure on one or two model entities (or the current selection when entities is omitted)."""
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if entities:
                if len(entities) > 2:
                    return self._result(False, "measure_entities takes one or two entities", SwErrors.swInvalidParameter)
                sel_err = self._select_model_refs(list(entities), unit)
                if sel_err:
                    return sel_err
            # IMeasure gives nothing for 0 or for 3+ selected entities. The selection left by a
            # select(append) with several matches (3, 4, 42 faces) was reported only as "Measure returned
            # no values" and filed as a server defect (Dec 2026 reports). Say what is selected instead.
            sel_types: List[str] = []
            try:
                sm = doc.SelectionManager
                n_sel = int(get_attr_or_call(sm, "GetSelectedObjectCount2", -1) or 0)
                type_names = {1: "edge", 2: "face", 3: "vertex", 4: "plane", 5: "axis", 22: "point",
                              20: "component", 9: "sketch segment", 11: "sketch point"}
                for i in range(1, min(n_sel, 6) + 1):
                    try:
                        sel_types.append(type_names.get(int(sm.GetSelectedObjectType3(i, -1)), "entity"))
                    except Exception:
                        sel_types.append("entity")
            except Exception:
                n_sel = -1
            if n_sel == 0:
                return self._result(False, "Nothing is selected: pass entities, or select one or two faces, edges, "
                                           "vertices, planes or axes first.", SwErrors.swSelectionError)
            if n_sel > 2:
                doc.ClearSelection2(True)
                return self._result(False, f"{n_sel} entities are selected ({', '.join(sel_types)}"
                                           f"{', ...' if n_sel > len(sel_types) else ''}); Measure works on one or two. "
                                           "Narrow the select filters (or use append: false) so exactly one or two "
                                           "remain, or pass entities.", SwErrors.swSelectionError,
                                    {"selected_count": n_sel})
            meas = get_attr_or_call(doc.Extension, "CreateMeasure")
            if meas is None:
                return self._result(False, "IMeasure is not available", SwErrors.swGeneralError)
            out: Dict[str, Any] = {}
            u = unit or "mm"
            L = lambda v: round(self._units.from_meters(float(v), unit), 6)  # noqa: E731

            def calc(arc_option: int) -> bool:
                try:
                    meas.ArcOption = arc_option  # 0 centre, 1 minimum, 2 maximum (arcs/circles)
                except Exception:
                    pass
                # Late binding exposes Calculate(Entities) as a property; reading it with no argument
                # measures the current selection.
                try:
                    return bool(meas.Calculate)
                except TypeError:
                    return bool(meas.Calculate(null_dispatch()))

            if not calc(1):
                doc.ClearSelection2(True)
                return self._result(False, "Measure failed for this selection (select one or two faces, edges, "
                                           "vertices, planes or axes).", SwErrors.swSelectionError)

            def num(name):
                try:
                    v = get_attr_or_call(meas, name)
                    v = float(v)
                    return None if v < 0 or math.isnan(v) else v  # -1 means not applicable
                except Exception:
                    return None

            dist = num("Distance")
            if dist is not None:
                out["min_distance"] = L(dist)
            normal_d = num("NormalDistance")
            if normal_d is not None:
                out["normal_distance"] = L(normal_d)
            for key, name in (("delta_x", "DeltaX"), ("delta_y", "DeltaY"), ("delta_z", "DeltaZ")):
                try:
                    if bool(get_attr_or_call(meas, "IsXyz")):
                        out[key] = L(get_attr_or_call(meas, name))
                except Exception:
                    pass
            ang = num("Angle")
            if ang is not None:
                out["angle_deg"] = round(math.degrees(ang), 6)
            for key, name, sq in (("length", "Length", False), ("perimeter", "Perimeter", False),
                                  ("area", "Area", True), ("diameter", "Diameter", False),
                                  ("radius", "Radius", False), ("arc_length", "ArcLength", False),
                                  ("total_length", "TotalLength", False)):
                v = num(name)
                if v is not None and v > 0:
                    out[key] = (round(v * (self._units.from_meters(1.0, unit) ** 2), 6) if sq else L(v))
            if entities and len(entities) == 2 and calc(0):
                cd = num("CenterDistance") if num("CenterDistance") is not None else num("Distance")
                if cd is not None:
                    out["center_distance"] = L(cd)
            if not out and n_sel == 2:
                # IMeasure returned -1 for everything on a plane face + Ø10 cylinder face pair in an
                # assembly (Dec 2026 report, reproduced on DINA-DRV-000), while each face measured fine
                # alone. Retry with the other arc options, then fall back to IModelDoc2.ClosestDistance.
                for arc_opt in (0, 2):
                    if calc(arc_opt):
                        d = num("Distance")
                        if d is not None:
                            out["min_distance"] = L(d)
                            break
                if not out:
                    try:
                        sm = doc.SelectionManager
                        o1, o2 = sm.GetSelectedObject6(1, -1), sm.GetSelectedObject6(2, -1)
                        p1 = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
                        p2 = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
                        d, (q1, q2) = com_out(doc.ClosestDistance(o1, o2, p1, p2), p1, p2)
                        if d is not None and float(d) >= 0:
                            out["min_distance"] = L(d)
                            if q1 and q2 and len(q1) >= 3 and len(q2) >= 3:
                                out["closest_points_mm"] = [[round(float(c) * 1000.0, 4) for c in q1[:3]],
                                                            [round(float(c) * 1000.0, 4) for c in q2[:3]]]
                            out["method"] = "ClosestDistance (IMeasure gave no values)"
                    except Exception as cd_ex:
                        logger.debug(f"ClosestDistance fallback failed: {cd_ex}")
            doc.ClearSelection2(True)
            if not out:
                return self._result(False, f"Measure returned no values for this selection "
                                           f"({', '.join(sel_types) or 'unknown entities'})",
                                    SwErrors.swGeneralError, {"selected_types": sel_types})
            parts = [f"{k}={v}" for k, v in out.items()]
            return self._result(True, f"Measured ({u}; area in {u}², angle in degrees): " + ", ".join(parts),
                                SwErrors.swSuccess, {"unit": u, **out})
        except Exception as e:
            logger.error(f"measure_entities error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"measure_entities error: {e}", SwErrors.swGeneralError)

    # ------------------------------------------------------------------ flat pattern
    def export_flat_pattern_dxf(self, filepath: str, bend_lines: bool = True, sketches: bool = False,
                                forming_tools: bool = False, configuration: Optional[str] = None) -> Dict:
        """Export the flat pattern of the active sheet-metal part to DXF/DWG (IPartDoc.ExportToDWG2)."""
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if self.get_document_type(doc) != "Part":
                return self._result(False, "export_flat_pattern_dxf needs a sheet-metal part", SwErrors.swInvalidDocumentType)
            if not filepath:
                return self._result(False, "filepath is required", SwErrors.swInvalidParameter)
            ext = os.path.splitext(filepath)[1].lower()
            if ext not in (".dxf", ".dwg"):
                filepath += ".dxf"
            from ..core import get_fs_policy
            ok_path, canonical, msg = get_fs_policy().validate_path(filepath, must_exist=False)
            if not ok_path:
                return self._result(False, f"Filesystem security violation: {msg}", SwErrors.swFileSaveError)
            filepath = canonical
            os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass
            # Is it sheet metal at all? A flat pattern feature exists only then.
            has_flat = False
            from ..core.com_compat import get_object_member
            feat = get_object_member(doc, "FirstFeature")
            guard = 0
            while feat is not None and guard < 20000:
                guard += 1
                if str(get_attr_or_call(feat, "GetTypeName2")) == "FlatPattern":
                    has_flat = True
                    break
                feat = get_object_member(feat, "GetNextFeature")
            if not has_flat:
                return self._result(False, "The active part has no flat pattern: it is not a sheet-metal part. Build "
                                           "it with set_sheet_metal_thickness / sheet_metal_face / flange first.",
                                    SwErrors.swInvalidDocumentType)
            model_path = str(get_attr_or_call(doc, "GetPathName") or "")
            if not model_path:
                return self._result(False, "Save the part first (save_document): the flat-pattern export reads the "
                                           "saved model.", SwErrors.swFileSaveError)
            # swExportDataSheetMetalOptions: 1 geometry, 4 bend lines, 8 sketches, 64 forming tools.
            options = 1 | (4 if bend_lines else 0) | (8 if sketches else 0) | (64 if forming_tools else 0)
            align = null_dispatch()
            views = null_dispatch()
            ok = doc.ExportToDWG2(filepath, model_path, 1, True, align, False, False, options, views)
            size = os.path.getsize(filepath) if os.path.exists(filepath) else 0
            if not ok or size == 0:
                return self._result(False, f"Flat-pattern export to '{filepath}' failed (ExportToDWG2 returned {ok}).",
                                    SwErrors.swExportError)
            data = {"path": filepath, "size_bytes": size, "bend_lines": bool(bend_lines), "options": options}
            try:
                data.update(self._dxf_extent(filepath) if filepath.lower().endswith(".dxf") else {})
            except Exception:
                pass
            # Cross-check against the part's own flat pattern (unfolded body box): a DXF of the folded part
            # was once reported as "flat size 338 x 500" for a ~1045 x 369 blank.
            expected = None
            try:
                expected = self._flat_pattern_size(doc) if hasattr(self, "_flat_pattern_size") else None
            except Exception:
                expected = None
            if expected and "flat_width_mm" in data:
                exp = sorted([expected["length_mm"], expected["width_mm"]], reverse=True)
                got = sorted([data["flat_width_mm"], data["flat_height_mm"]], reverse=True)
                data["expected_flat_mm"] = exp
                # The flat body box can include the bend-relief/rounding of the sheet; allow 2 % + 1 mm.
                if any(abs(g - e) > 0.02 * e + 1.0 for g, e in zip(got, exp)):
                    return self._result(
                        False,
                        f"The DXF written to '{filepath}' measures {got[0]} x {got[1]} mm, but the part's flat pattern "
                        f"is {exp[0]} x {exp[1]} mm, so it is not the unfolded blank. Check that the part has a single "
                        "Flat-Pattern feature (get_feature_tree) and rebuilds cleanly, then export again.",
                        SwErrors.swExportError, data)
            ext_note = (f", flat size {data['flat_width_mm']} x {data['flat_height_mm']} mm"
                        if "flat_width_mm" in data else "")
            return self._result(True, f"Exported flat pattern to '{filepath}' ({size:,} bytes{ext_note})",
                                SwErrors.swSuccess, data)
        except Exception as e:
            logger.error(f"export_flat_pattern_dxf error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"export_flat_pattern_dxf error: {e}", SwErrors.swExportError)

    @staticmethod
    def _dxf_extent(path: str) -> Dict[str, Any]:
        """
        Width/height of what the DXF actually draws, from the coordinates of its entities (lines, arcs,
        circles, polylines, splines). The header's $EXTMIN/$EXTMAX can be stale, so it is only a fallback.
        """
        with open(path, "r", errors="ignore") as fh:
            lines = [ln.strip() for ln in fh.read(20_000_000).splitlines()]
        pairs = list(zip(lines[0::2], lines[1::2])) if len(lines) % 2 == 0 else list(zip(lines[0::2], lines[1::2]))
        xs, ys = [], []
        in_entities = False
        ent, cur = None, {}

        geometry = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "VERTEX", "SPLINE", "ELLIPSE"}

        def flush():
            # Only geometry: text (notes, the Educational-edition watermark) has insertion points too.
            if ent is None or ent not in geometry:
                return
            if ent in ("CIRCLE", "ARC") and "10" in cur and "40" in cur:
                cx, cy, r = cur["10"][0], cur["20"][0], cur["40"][0]
                xs.extend([cx - r, cx + r]); ys.extend([cy - r, cy + r])
            else:
                for kx, ky in (("10", "20"), ("11", "21")):
                    xs.extend(cur.get(kx, [])); ys.extend(cur.get(ky, []))

        for code, val in pairs:
            if code == "2" and val == "ENTITIES":
                in_entities = True
                continue
            if not in_entities:
                continue
            if code == "0":
                flush()
                if val == "ENDSEC":
                    break
                ent, cur = val, {}
                continue
            if code in ("10", "20", "11", "21", "40"):
                try:
                    cur.setdefault(code, []).append(float(val))
                except ValueError:
                    pass
        if xs and ys:
            return {"flat_width_mm": round(max(xs) - min(xs), 3), "flat_height_mm": round(max(ys) - min(ys), 3),
                    "extent_source": "entities"}
        vals = {}
        for key in ("$EXTMIN", "$EXTMAX"):
            if key in lines:
                i = lines.index(key)
                pair = {}
                for j in range(i + 1, min(i + 9, len(lines) - 1), 2):
                    if lines[j] in ("10", "20"):
                        pair[lines[j]] = float(lines[j + 1])
                vals[key] = pair
        if "$EXTMIN" in vals and "$EXTMAX" in vals and len(vals["$EXTMIN"]) == 2 and len(vals["$EXTMAX"]) == 2:
            return {"flat_width_mm": round(vals["$EXTMAX"]["10"] - vals["$EXTMIN"]["10"], 3),
                    "flat_height_mm": round(vals["$EXTMAX"]["20"] - vals["$EXTMIN"]["20"], 3),
                    "extent_source": "header"}
        return {}
