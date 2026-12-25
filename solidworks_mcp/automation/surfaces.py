"""
Surface modelling (one tool, `surface`, with a `kind`)
------------------------------------------------------
extrude / revolve / loft / sweep / boundary / planar / offset / fill / ruled surfaces, knit (optionally into a
solid), trim, extend, thicken (boss) and cut with a surface. Requested in the 30 Nov feature report
("Surfaces tab has 0% coverage"). Selection marks follow the SOLIDWORKS API help for each method.
"""

import logging
import math
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call

logger = logging.getLogger(__name__)

SURFACE_KINDS = ("extrude", "revolve", "loft", "sweep", "planar", "offset", "fill", "ruled", "knit", "trim",
                 "extend", "thicken", "cut", "boundary")
_THICKEN_SIDE = {"one": 0, "two": 1, "both": 2}


def _nv():
    return win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)


class SurfaceOperations:
    """Mixin (needs Feature3DOperations helpers): the `surface` tool."""

    def _sheet_count(self, doc) -> int:
        try:
            return len(list(doc.GetBodies2(1, True) or []))
        except Exception:
            return 0

    def surface(self, kind: str, sketch: Optional[str] = None, profiles: Optional[List[str]] = None,
                path: Optional[str] = None, faces: Optional[List[Dict[str, Any]]] = None,
                edges: Optional[List[Dict[str, Any]]] = None, tool: Optional[Dict[str, Any]] = None,
                remove: Optional[List[List[float]]] = None, depth: Optional[float] = None,
                distance: Optional[float] = None, angle: float = 360.0, thickness: Optional[float] = None,
                side: str = "one", both_directions: bool = False, reverse: bool = False,
                form_solid: bool = False, merge: bool = True, closed: bool = False, linear: bool = False,
                unit: Optional[str] = None, profiles2: Optional[List[str]] = None) -> Dict:
        kind = str(kind or "").lower()
        if kind not in SURFACE_KINDS:
            return self._result(False, f"kind must be one of: {', '.join(SURFACE_KINDS)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self._part_doc()
            if err:
                return err
            fm = doc.FeatureManager
            m = lambda v: self._units.to_meters(float(v), unit)  # noqa: E731
            n_sheets0 = self._sheet_count(doc)

            def need(cond, msg):
                if not cond:
                    raise ValueError(msg)

            def sel_sketch(name, append=False, mark=0):
                need(name, f"{kind} needs sketch")
                if not self._select_sketch(doc, name, append, mark):
                    raise LookupError(f"sketch '{name}' not found")

            def sel_refs(refs, mark, what):
                need(refs, f"{kind} needs {what}")
                e = self._select_model_refs(list(refs), unit, marks=[mark] * len(refs))
                if e:
                    raise LookupError(e.get("message"))

            build = None
            expect = None
            extra: Dict[str, Any] = {"kind": kind}
            if kind == "extrude":
                need(depth, "extrude needs depth")
                doc.ClearSelection2(True)
                sel_sketch(sketch)
                d = m(depth)
                build = lambda: fm.FeatureExtruRefSurface2(  # noqa: E731
                    not both_directions, False, bool(reverse), 0, 0, d, d if both_directions else 0.0,
                    False, False, False, False, 0.0, 0.0, False, False, False, False, False, False, False, False)
            elif kind == "revolve":
                doc.ClearSelection2(True)
                sel_sketch(sketch)
                a = math.radians(float(angle or 360))
                build = lambda: fm.InsertRevolvedRefSurface(a, bool(reverse), 0.0, 0)  # noqa: E731
            elif kind == "loft":
                need(profiles and len(profiles) >= 2, "loft needs at least two profiles")
                doc.ClearSelection2(True)
                for i, p in enumerate(profiles):
                    sel_sketch(p, i > 0, 1)
                build = lambda: doc.InsertLoftRefSurface2(bool(closed), True, False, 1.0, 0, 0)  # noqa: E731
            elif kind == "boundary":
                need(profiles and len(profiles) >= 2, "boundary needs at least two profiles (direction 1)")
                need(len(profiles) <= 3 and len(profiles2 or []) <= 3, "boundary takes up to 3 curves per direction")
                dirs = [list(profiles), list(profiles2 or [])]
                doc.ClearSelection2(True)
                for di, curves in enumerate(dirs):
                    for i, p in enumerate(curves):
                        # marks from the InsertNetBlend2 help: 8193/16385/24577 direction 1, +1 for direction 2
                        sel_sketch(p, bool(di or i), 8193 + 8192 * i + di)

                def build():
                    for di, curves in enumerate(dirs):
                        for i in range(len(curves)):
                            fm.SetNetBlendCurveData(di, i, 0, 0.0, 1.0, True)
                        fm.SetNetBlendDirectionData(di, 32, 0, False, False)
                    return fm.InsertNetBlend2(2, len(dirs[0]), len(dirs[1]), False, 0.0001, False, bool(merge), True, True,
                                              False, -1.0, -1.0, False, -1, False, False, -1.0, False, -1.0, True, False)
            elif kind == "sweep":
                doc.ClearSelection2(True)
                sel_sketch(sketch, False, 1)
                sel_sketch(path, True, 4)
                build = lambda: fm.InsertSweepSurface3(False, 0, False, False, 0, 0, 0, False, False, 0.0, True,  # noqa: E731
                                                       False, 0.0, 0)
            elif kind == "planar":
                if sketch:
                    doc.ClearSelection2(True)
                    sel_sketch(sketch)
                else:
                    sel_refs(edges, 0, "sketch or edges (a closed loop)")
                build = lambda: get_attr_or_call(doc, "InsertPlanarRefSurface")  # noqa: E731
            elif kind == "offset":
                sel_refs(faces, 0, "faces")
                d = m(distance or 0)
                build = lambda: doc.InsertOffsetSurface(d, bool(reverse))  # noqa: E731
            elif kind == "fill":
                sel_refs(edges, 1, "edges bounding the gap")
                opts = 1 | (2 if form_solid else 0) | (4 if merge else 0)
                empty = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_VARIANT, [])
                build = lambda: fm.InsertFillSurface2(3, opts, empty, empty, empty, empty)  # noqa: E731
            elif kind == "ruled":
                sel_refs(edges, 4, "edges")  # mark 4 = default face side (API help; mark 6 = the other face)
                d = m(distance or 10)
                # swRuledSurfaceType_e: 1 tangent to surface, 2 normal to surface. On a planar surface edge the
                # normal type returned a feature that was not kept in the tree, so the other type is tried next.
                order = [2, 1] if str(side).lower() == "normal" else [1, 2]

                def build():
                    for typ in order:
                        f = fm.InsertRuledSurfaceFromEdge2(typ, d, False, bool(reverse), False, 0.0, False, 0.0, 0.0, 0.0,
                                                           False)
                        if f is not None and self._feature_by_name(doc, str(get_attr_or_call(f, "Name"))) is not None:
                            extra["ruled_type"] = "normal" if typ == 2 else "tangent"
                            return f
                        sel_refs(edges, 4, "edges")
                    return None
            elif kind == "knit":
                # Knit takes surface BODIES with mark 1 (API example), not faces: pick the faces, then select
                # their bodies by name.
                sel_refs(faces, 0, "faces of the surfaces to knit")
                smgr = doc.SelectionManager
                names = []
                for i in range(1, int(smgr.GetSelectedObjectCount2(-1)) + 1):
                    try:
                        bn = str(get_attr_or_call(get_attr_or_call(smgr.GetSelectedObject6(i, -1), "GetBody"), "Name"))
                        if bn not in names:
                            names.append(bn)
                    except Exception:
                        pass
                need(len(names) >= 2, "knit needs faces on at least two different surface bodies")
                doc.ClearSelection2(True)
                for i, bn in enumerate(names):
                    if not doc.Extension.SelectByID2(bn, "SURFACEBODY", 0, 0, 0, i > 0, 1, _nv(), 0):
                        raise LookupError(f"could not select surface body '{bn}'")
                extra["bodies"] = names
                build = lambda: fm.InsertSewRefSurface(True, bool(form_solid), True, 0.0001, 0.0001)  # noqa: E731
                expect = "add" if form_solid else None
            elif kind == "trim":
                # IFeatureManager.PreTrimSurface/PostTrimSurface built nothing through the API for any selection
                # order or marks tried, so trim = split line (project the trim sketch onto the surface faces)
                # followed by Delete Face (no patch) on the pieces at the `remove` points.
                need(sketch, "trim needs sketch: the trim line/contour, in a sketch facing the surface")
                need(faces, "trim needs faces: the surface face(s) to trim")
                need(remove, "trim needs remove: a point [x, y, z] on each piece to remove")
                split = self.curve(kind="split_line", sketch=sketch, faces=faces, unit=unit)
                if not split.get("success"):
                    return self._result(False, f"trim: the trim sketch did not split the surface: {split.get('message')}",
                                        SwErrors.swFeatureError, split.get("data"))
                extra["split_feature"] = split["data"].get("feature_name")

                def build():
                    doc.ClearSelection2(True)
                    for i, p in enumerate(remove):
                        r = self._select_nearest_topology(doc, "face", [m(c) for c in p], 0, i > 0)
                        if not r.get("success"):
                            raise LookupError(f"no surface piece at {p}: {r.get('message')}")
                    return doc.Extension.InsertDeleteFace(0)
            elif kind == "extend":
                sel_refs(edges, 0, "edges to extend")
                d = m(distance or 5)
                build = lambda: doc.InsertExtendSurface(bool(linear), 0, d)  # noqa: E731
            elif kind == "thicken":
                need(thickness, "thicken needs thickness")
                sel_refs(faces, 1, "faces of the surface to thicken")
                t = m(thickness)
                sd = _THICKEN_SIDE.get(str(side).lower(), 0)
                build = lambda: fm.FeatureBossThicken(t, sd, 0, bool(form_solid), bool(merge), False, True)  # noqa: E731
                expect = "add"
            elif kind == "cut":
                sel_refs(faces, 0, "faces of the cutting surface (or a plane)")
                empty = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [])
                errv = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)

                def build():
                    r = fm.InsertCutSurface(bool(reverse), -1, False, True, empty, errv)
                    return r[0] if isinstance(r, tuple) else r
                expect = "remove"
            res = self._run_feature(doc, f"Surface {kind}", build,
                                    {"extrude": "Select a sketch (open or closed).",
                                     "revolve": "The sketch needs a centreline to revolve about.",
                                     "fill": "Pick every edge of the closed boundary.",
                                     "boundary": "Direction 2 curves must touch every direction 1 curve; add Pierce/Coincident "
                                                 "relations.",
                                     "knit": "The surfaces must share edges (gaps under 0.1 mm).",
                                     "trim": "The remove points must lie on the split pieces.",
                                     "cut": "The surface must cut fully through the body; try reverse=true.",
                                     }.get(kind, ""), extra, expect, subfeature=kind in ("ruled", "trim", "extend"))
            if res.get("success"):
                n1 = self._sheet_count(doc)
                res["data"]["surface_bodies_before"] = n_sheets0
                res["data"]["surface_bodies_after"] = n1
                res["message"] += f"; surface bodies {n_sheets0}->{n1}"
            return res
        except (ValueError, LookupError) as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter if isinstance(e, ValueError)
                                else SwErrors.swSelectionError)
        except Exception as e:
            return self._err(e, f"surface {kind}")
