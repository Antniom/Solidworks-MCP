"""
Evaluate tools (one tool, `evaluate`, with an `action`)
-------------------------------------------------------
geometry_check (IBody2.Check3 faults), draft_analysis (per-face draft against a pull direction, undercuts),
thickness_analysis (wall thickness by inward rays from each face), clearance (minimum gap between assembly
components), section_properties (area, centroid, inertia of a planar face/section), mass_properties
(mass, centre of mass, moments of inertia and principal axes). Requested in the 30 Nov Evaluate report.
"""

import itertools
import logging
import math
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import com_out, component_suppressed, get_attr_or_call, invoke_method, resolve_lightweight

logger = logging.getLogger(__name__)

EVALUATE_ACTIONS = ("geometry_check", "draft_analysis", "thickness_analysis", "clearance", "section_properties",
                    "mass_properties")


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


class EvaluateOperations:
    """Mixin: the `evaluate` tool."""

    def _face_point_normal(self, face) -> Optional[tuple]:
        """A point on the face (closest to its box centre) and the outward normal there (metres)."""
        try:
            box = list(get_attr_or_call(face, "GetBox"))
            c = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
            p = list(face.GetClosestPointOn(c[0], c[1], c[2]))[:3]
            surf = get_attr_or_call(face, "GetSurface")
            if bool(get_attr_or_call(surf, "IsPlane")):
                # IFace2.Normal is the outward normal of a planar face (already accounts for the face sense)
                return p, _unit(list(get_attr_or_call(face, "Normal"))[:3])
            ev = list(surf.EvaluateAtPoint(p[0], p[1], p[2]))
            n = _unit(ev[3:6])
            if not bool(get_attr_or_call(face, "FaceInSurfaceSense")):
                n = [-x for x in n]
            return p, n
        except Exception:
            return None

    def evaluate(self, action: str, pull: Optional[List[float]] = None, min_draft: float = 1.0,
                 min_thickness: Optional[float] = None, max_faces: int = 400,
                 faces: Optional[List[Dict[str, Any]]] = None, components: Optional[List[str]] = None,
                 unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        if action not in EVALUATE_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(EVALUATE_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            mm = lambda v: round(self._units.from_meters(float(v), unit), 4)  # noqa: E731
            dtype = self.get_document_type(doc)
            if action == "clearance":
                return self._clearance(doc, components, unit)
            if action == "mass_properties":
                mp = get_attr_or_call(doc.Extension, "CreateMassProperty")
                if mp is None:
                    return self._result(False, "mass properties unavailable", SwErrors.swFeatureError)
                try:
                    mp.UseSystemUnits = True
                except Exception:
                    pass
                com = [mm(v) for v in list(get_attr_or_call(mp, "CenterOfMass"))]
                moi_c = [round(float(v), 9) for v in list(mp.GetMomentOfInertia(0))]   # about centre of mass
                pm = [round(float(v), 9) for v in list(get_attr_or_call(mp, "PrincipleMomentsOfInertia"))]
                axes = []
                for i in range(3):
                    try:
                        axes.append([round(float(v), 6) for v in list(mp.PrincipleAxesOfInertia(i))])
                    except Exception:
                        pass
                data = {"mass_kg": round(float(get_attr_or_call(mp, "Mass")), 6),
                        "volume_mm3": round(float(get_attr_or_call(mp, "Volume")) * 1e9, 3),
                        "surface_area_mm2": round(float(get_attr_or_call(mp, "SurfaceArea")) * 1e6, 3),
                        "center_of_mass": com, "inertia_tensor_at_com_kg_m2": moi_c,
                        "principal_moments_kg_m2": pm, "principal_axes": axes, "density_kg_m3": round(float(get_attr_or_call(mp, "Density")), 3)}
                return self._result(True, f"Mass {data['mass_kg']} kg, centre of mass {com}, principal moments {pm} kg*m^2",
                                    SwErrors.swSuccess, data)
            if action == "section_properties":
                if not faces:
                    return self._result(False, "section_properties needs faces (planar faces or a planar section)",
                                        SwErrors.swInvalidParameter)
                e = self._select_model_refs(list(faces), unit)
                if e:
                    return e
                sm = doc.SelectionManager
                objs = [sm.GetSelectedObject6(i, -1) for i in range(1, int(sm.GetSelectedObjectCount2(-1)) + 1)]
                arr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, objs)
                doc.ClearSelection2(True)  # objects already selected make the call fail with status 1 (API help)
                r = list(invoke_method(doc.Extension, "GetSectionProperties2", arr) or [])
                if not r or int(r[0]) != 0:
                    why = {1: "invalid input", 2: "faces are not in the same or parallel planes",
                           3: "unable to compute"}.get(int(r[0]) if r else -1, "no result")
                    return self._result(False, f"section properties failed: {why}; pick planar faces",
                                        SwErrors.swFeatureError)
                data = {"area_mm2": round(r[1] * 1e6, 4), "centroid": [mm(v) for v in r[2:5]],
                        "moments_of_inertia_m4": {"xx": r[5], "yy": r[6], "zz": r[7], "-xy": r[8], "-zx": r[9], "-yz": r[10]},
                        "polar_moment_m4": r[11], "principal_angle_deg": round(math.degrees(r[12]), 4),
                        "principal_moments_m4": [r[13], r[14]],
                        "principal_axes": [[round(v, 6) for v in r[15:18]], [round(v, 6) for v in r[18:21]],
                                           [round(v, 6) for v in r[21:24]]]}
                return self._result(True, f"Section area {data['area_mm2']} mm^2, centroid {data['centroid']}",
                                    SwErrors.swSuccess, data)
            if dtype != "Part":
                return self._result(False, f"{action} needs a part document", SwErrors.swInvalidDocumentType)
            bodies = list(doc.GetBodies2(0, True) or [])
            if not bodies:
                return self._result(False, "no solid bodies", SwErrors.swFeatureError)
            if action == "geometry_check":
                faults = []
                for bi, b in enumerate(bodies, 1):
                    try:
                        fe = get_attr_or_call(b, "Check3")
                        n = int(get_attr_or_call(fe, "Count") or 0) if fe is not None else 0
                        for i in range(n):
                            faults.append({"body": bi, "error_code": int(fe.ErrorCode(i))})
                    except Exception as ex:
                        faults.append({"body": bi, "check_failed": str(ex)})
                short_edges = []
                for bi, b in enumerate(bodies, 1):
                    for ed in list(get_attr_or_call(b, "GetEdges") or []):
                        try:
                            cv = get_attr_or_call(ed, "GetCurve")
                            prm = get_attr_or_call(ed, "GetCurveParams2")
                            L = cv.GetLength3(prm[6], prm[7])
                            if L < 1e-5:
                                short_edges.append({"body": bi, "length_mm": round(L * 1000, 6),
                                                    "at": [mm(v) for v in prm[:3]]})
                        except Exception:
                            pass
                ok = not faults
                return self._result(True, ("Geometry check: no faults" if ok else f"Geometry check: {len(faults)} fault(s)")
                                    + (f"; {len(short_edges)} edge(s) under 0.01 mm" if short_edges else ""),
                                    SwErrors.swSuccess, {"valid": ok, "faults": faults, "short_edges": short_edges[:50],
                                                         "bodies": len(bodies)})
            if action == "draft_analysis":
                d = _unit(pull or [0, 1, 0])
                rows = []
                counts = {"positive": 0, "negative": 0, "requires_draft": 0, "straddle": 0}
                for bi, b in enumerate(bodies, 1):
                    for fi, f in enumerate(list(get_attr_or_call(b, "GetFaces") or [])[:max_faces], 1):
                        pn = self._face_point_normal(f)
                        if pn is None:
                            continue
                        p, n = pn
                        ang = math.degrees(math.asin(max(-1.0, min(1.0, sum(n[i] * d[i] for i in range(3))))))
                        cat = ("positive" if ang >= min_draft else "negative" if ang <= -min_draft else "requires_draft")
                        counts[cat] += 1
                        if cat != "positive" and abs(abs(ang) - 90) > 1e-6:
                            rows.append({"body": bi, "face": fi, "draft_deg": round(ang, 3), "category": cat,
                                         "point": [mm(v) for v in p]})
                need = [r for r in rows if r["category"] == "requires_draft"]
                return self._result(True, f"Draft analysis (pull {d}, min {min_draft} deg): {counts['positive']} positive, "
                                          f"{counts['negative']} negative, {counts['requires_draft']} need draft",
                                    SwErrors.swSuccess, {"pull": d, "min_draft_deg": min_draft, "counts": counts,
                                                         "faces": rows[:200], "requires_draft": need[:100]})
            if action == "thickness_analysis":
                pts, vecs, meta = [], [], []
                for bi, b in enumerate(bodies, 1):
                    for fi, f in enumerate(list(get_attr_or_call(b, "GetFaces") or [])[:max_faces], 1):
                        pn = self._face_point_normal(f)
                        if pn is None:
                            continue
                        p, n = pn
                        q = [p[i] - n[i] * 1e-6 for i in range(3)]  # just inside the face
                        pts += q
                        vecs += [-c for c in n]
                        meta.append((bi, fi, p))
                if not meta:
                    return self._result(False, "no faces to analyse", SwErrors.swFeatureError)
                barr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, bodies)
                parr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, pts)
                varr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, vecs)
                n_hits = doc.RayIntersections(barr, parr, varr, 1 | 4, 0.0, 0.0)  # entry + exit hits
                raw = list(get_attr_or_call(doc, "GetRayIntersectionsPoints") or []) if n_hits else []
                best: Dict[int, float] = {}
                for k in range(0, len(raw), 9):
                    ray = int(raw[k + 1])
                    hp = raw[k + 3:k + 6]
                    dist = math.dist(hp, meta[ray][2])
                    if dist > 2e-6 and (ray not in best or dist < best[ray]):
                        best[ray] = dist
                rows = [{"body": meta[r][0], "face": meta[r][1], "thickness": mm(t), "point": [mm(v) for v in meta[r][2]]}
                        for r, t in sorted(best.items(), key=lambda kv: kv[1])]
                if not rows:
                    return self._result(False, "no wall found by the inward rays", SwErrors.swFeatureError)
                thin = [r for r in rows if min_thickness is not None and r["thickness"] < float(min_thickness)]
                return self._result(True, f"Thickness: minimum {rows[0]['thickness']} at face {rows[0]['face']} "
                                          f"(body {rows[0]['body']}), maximum {rows[-1]['thickness']}"
                                          + (f"; {len(thin)} face(s) thinner than {min_thickness}" if min_thickness is not None else ""),
                                    SwErrors.swSuccess, {"min": rows[0], "max": rows[-1], "thin_faces": thin[:100],
                                                         "faces": rows[:200], "unit": unit or "mm"})
        except Exception as e:
            logger.exception("evaluate")
            return self._result(False, f"evaluate {action} error: {e}", SwErrors.swGeneralError)
        return self._result(False, "unhandled", SwErrors.swInvalidParameter)

    def _clearance(self, doc, components: Optional[List[str]], unit: Optional[str]) -> Dict:
        if self.get_document_type(doc) != "Assembly":
            return self._result(False, "clearance needs an assembly", SwErrors.swInvalidDocumentType)
        resolve_lightweight(doc)
        comps = list(get_attr_or_call(doc, "GetComponents", True) or [])
        if components:
            want = set(components)
            comps = [c for c in comps if str(get_attr_or_call(c, "Name2")) in want]
        comps = [c for c in comps if not component_suppressed(c)]
        if len(comps) < 2:
            return self._result(False, "clearance needs at least two (unsuppressed) components", SwErrors.swInvalidParameter)
        if len(comps) > 40:
            return self._result(False, f"{len(comps)} components: pass components (names) to limit the pairs",
                                SwErrors.swInvalidParameter)
        rows = []
        for a, b in itertools.combinations(comps, 2):
            p1 = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
            p2 = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None)
            try:
                d, (q1, q2) = com_out(doc.ClosestDistance(a, b, p1, p2), p1, p2)
                d = float(d)
            except Exception:
                continue
            if d < 0:
                continue
            rows.append({"a": str(get_attr_or_call(a, "Name2")), "b": str(get_attr_or_call(b, "Name2")),
                         "distance": round(self._units.from_meters(d, unit), 4),
                         "points": [[round(self._units.from_meters(float(c), unit), 4) for c in list(q)[:3]]
                                    for q in (q1, q2) if q is not None]})
        rows.sort(key=lambda r: r["distance"])
        if not rows:
            return self._result(False, "no distances could be measured", SwErrors.swFeatureError)
        return self._result(True, f"Minimum clearance {rows[0]['distance']} between {rows[0]['a']} and {rows[0]['b']} "
                                  f"({len(rows)} pairs; 0 = touching or overlapping, use check_interference)",
                            SwErrors.swSuccess, {"pairs": rows[:200], "min": rows[0]})
