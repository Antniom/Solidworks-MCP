"""
Sketch tools beyond the basic shapes
------------------------------------
Shapes: straight/arc slots, ellipses, splines, sketch points (2D and 3D sketches).
Edits (sketch_edit): fillet, chamfer, offset, convert model edges, trim, extend, mirror, linear and
circular sketch patterns. 3D sketches: create_sketch {"plane": "3d"}, then sketch_draw line/spline/
point with world points.

Sketch entities are picked by position, as in sketch_constraints: {"point": [x, y]} / {"segment": [x, y]}
(sketch-local) or [x, y, z] (world). Every result lists the entities the operation created, in world mm,
so the caller can check the geometry without another call.
"""

import logging
import math
import traceback
from typing import Any, Dict, List, Optional, Tuple

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, null_dispatch
from ..core.sketch_guard import direct_sketch, sketch_frame, sketch_to_world_mm

logger = logging.getLogger(__name__)

# swSketchSlotCreationType_e / swSketchSlotLengthType_e
_SLOT_LINE, _SLOT_ARC = 0, 2
_SLOT_CENTER_CENTER, _SLOT_FULL_LENGTH = 0, 1
# swSketchChamferType_e
_CHAMFER = {"distance_angle": 0, "distance_distance": 1, "equal_distance": 2}
_KEEP_CORNERS = 1  # swConstrainedCornerKeepGeometry: no modal prompt
_SEG_TYPES = {0: "line", 1: "arc", 2: "ellipse", 3: "spline", 4: "text", 5: "parabola"}

EDIT_ACTIONS = ("fillet", "chamfer", "offset", "convert", "trim", "extend", "mirror",
                "linear_pattern", "circular_pattern")


def _dbl_array(values: List[float]) -> Any:
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


class SketchToolOperations:
    """Mixin: extra sketch shapes, sketch_edit operations and 3D sketches."""

    # ---------------------------------------------------------------- helpers
    def _sketch_is_3d(self, sk: Any) -> bool:
        try:
            return bool(get_attr_or_call(sk, "Is3D"))
        except Exception:
            return False

    def _segments(self, sk: Any) -> List[Any]:
        return list(get_attr_or_call(sk, "GetSketchSegments") or [])

    def _seg_key(self, seg: Any) -> Tuple:
        """Identity of a segment by type and geometry. ISketchSegment.GetID is not unique for entities
        created with AddToDB (a slot and a later ellipse both reported (0, 1)), so it cannot be used."""
        try:
            t = int(get_attr_or_call(seg, "GetType"))
        except Exception:
            t = -1
        try:
            ln = round(float(get_attr_or_call(seg, "GetLength")), 7)
        except Exception:
            ln = None
        return (t, ln) + tuple(round(v, 7) for v in self._seg_geom_m(seg))

    def _seg_geom_m(self, seg: Any) -> List[float]:
        out: List[float] = []
        for name in ("GetStartPoint2", "GetEndPoint2", "GetCenterPoint2"):
            try:
                p = get_attr_or_call(seg, name)
                if p is not None:
                    out += [float(get_attr_or_call(p, "X")), float(get_attr_or_call(p, "Y")),
                            float(get_attr_or_call(p, "Z"))]
            except Exception:
                pass
        return out

    def _to_world_mm(self, frame: Optional[Dict], is_3d: bool, p: Any) -> Optional[List[float]]:
        try:
            x, y, z = (float(get_attr_or_call(p, k)) * 1000.0 for k in ("X", "Y", "Z"))
        except Exception:
            return None
        if is_3d or not frame:
            return [round(x, 4) + 0.0, round(y, 4) + 0.0, round(z, 4) + 0.0]
        return sketch_to_world_mm(frame, x, y)

    def _describe(self, doc: Any, sk: Any, segs: List[Any]) -> List[Dict[str, Any]]:
        frame = None if self._sketch_is_3d(sk) else sketch_frame(doc)
        is3 = frame is None
        out = []
        for s in segs[:60]:
            d: Dict[str, Any] = {}
            try:
                d["type"] = _SEG_TYPES.get(int(get_attr_or_call(s, "GetType")), "other")
            except Exception:
                d["type"] = "other"
            try:
                if bool(get_attr_or_call(s, "ConstructionGeometry")):
                    d["construction"] = True
            except Exception:
                pass
            for key, name in (("start_mm", "GetStartPoint2"), ("end_mm", "GetEndPoint2"), ("center_mm", "GetCenterPoint2")):
                try:
                    p = get_attr_or_call(s, name)
                    if p is not None:
                        w = self._to_world_mm(frame, is3, p)
                        if w is not None:
                            d[key] = w
                except Exception:
                    pass
            if d["type"] == "arc":
                try:
                    d["radius_mm"] = round(float(get_attr_or_call(s, "GetRadius")) * 1000.0, 4)
                except Exception:
                    pass
            try:
                d["length_mm"] = round(float(get_attr_or_call(s, "GetLength")) * 1000.0, 4)
            except Exception:
                pass
            out.append(d)
        return out

    def _new_segments(self, sk: Any, before: Any) -> List[Any]:
        """Segments not in the `before` snapshot (a Counter of keys: identical duplicates count)."""
        from collections import Counter
        left = Counter(before)
        out = []
        for s in self._segments(sk):
            k = self._seg_key(s)
            if left[k] > 0:
                left[k] -= 1
            else:
                out.append(s)
        return out

    def _snapshot(self, sk: Any) -> Any:
        from collections import Counter
        return Counter(self._seg_key(s) for s in self._segments(sk))

    def _xy_m(self, value: Any, unit: Optional[str]) -> Tuple[float, float]:
        """Sketch-local metres from [x, y] (sketch) or [x, y, z] (world point on the sketch plane)."""
        return self._pick_xy_m(value, unit)

    def _xyz_m(self, sk: Any, value: Any, unit: Optional[str]) -> Tuple[float, float, float]:
        """Coordinates for SketchManager calls: sketch-local x, y, 0 in a 2D sketch; world x, y, z in 3D."""
        if self._sketch_is_3d(sk):
            if not isinstance(value, (list, tuple)) or len(value) != 3:
                raise ValueError(f"a 3D sketch takes world points [x, y, z]; got {value!r}")
            return tuple(self._units.to_meters(float(c), unit) for c in value)  # type: ignore[return-value]
        x, y = self._xy_m(value, unit)
        return x, y, 0.0

    def _created(self, doc: Any, sk: Any, before: Any, what: str, extra: Optional[Dict] = None) -> Dict:
        new = self._new_segments(sk, before)
        if not new:
            return self._result(False, f"SolidWorks created no {what} (the API returned nothing or the geometry "
                                       "was rejected).", SwErrors.swSketchError, extra or {})
        data = dict(extra or {})
        data["created"] = self._describe(doc, sk, new)
        data["created_count"] = len(new)
        data["sketch_status"] = self._sketch_status(sk)
        try:
            doc.ClearSelection2(True)
        except Exception:
            pass
        return self._result(True, f"{what}: {len(new)} sketch entit{'y' if len(new) == 1 else 'ies'} created",
                            SwErrors.swSuccess, data)

    # ---------------------------------------------------------------- shapes
    def draw_slot(self, start=None, end=None, width: float = 10.0, center=None, length_type: str = "center",
                  direction: str = "ccw", unit: Optional[str] = None) -> Dict:
        """Straight slot from start to end, or arc slot around `center` from start to end; `width` across."""
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            if self._sketch_is_3d(sk):
                return self._result(False, "Slots need a 2D sketch.", SwErrors.swSketchError)
            if width is None or float(width) <= 0:
                return self._result(False, "width must be > 0", SwErrors.swInvalidParameter)
            if start is None or end is None:
                return self._result(False, "a slot needs start and end", SwErrors.swInvalidParameter)
            x1, y1 = self._xy_m(start, unit)
            x2, y2 = self._xy_m(end, unit)
            w = self._units.to_meters(float(width), unit)
            lt = _SLOT_FULL_LENGTH if str(length_type).lower() in ("overall", "full", "full_length") else _SLOT_CENTER_CENTER
            before = self._snapshot(sk)
            sm = doc.SketchManager
            with direct_sketch(doc):
                if center is None:
                    if math.hypot(x2 - x1, y2 - y1) < 1e-9:
                        return self._result(False, "start and end are the same point", SwErrors.swInvalidParameter)
                    slot = sm.CreateSketchSlot(_SLOT_LINE, lt, w, x1, y1, 0, x2, y2, 0, 0, 0, 0, 1, False)
                else:
                    cx, cy = self._xy_m(center, unit)
                    r1, r2 = math.hypot(x1 - cx, y1 - cy), math.hypot(x2 - cx, y2 - cy)
                    if r1 < 1e-9 or abs(r1 - r2) > 1e-5:
                        return self._result(False, f"arc slot: start and end must be the same distance from center "
                                                   f"({r1 * 1000:.4f} vs {r2 * 1000:.4f} mm)", SwErrors.swInvalidParameter)
                    d = -1 if str(direction).lower() in ("cw", "clockwise") else 1
                    slot = sm.CreateSketchSlot(_SLOT_ARC, lt, w, cx, cy, 0, x1, y1, 0, x2, y2, 0, d, False)
            if slot is None:
                return self._result(False, "SolidWorks did not create the slot (CreateSketchSlot returned nothing).",
                                    SwErrors.swSketchError)
            return self._created(doc, sk, before, "Slot", {"width": width, "arc": center is not None,
                                                            "length_type": "overall" if lt else "center"})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            logger.error(f"draw_slot error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"draw_slot error: {e}", SwErrors.swSketchError)

    def draw_ellipse(self, center=None, major_radius: float = 20.0, minor_radius: float = 10.0,
                     angle: float = 0.0, unit: Optional[str] = None) -> Dict:
        """Ellipse: centre, semi-axes, major axis at `angle` degrees from sketch +X."""
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            if self._sketch_is_3d(sk):
                return self._result(False, "Ellipses need a 2D sketch.", SwErrors.swSketchError)
            R, r = float(major_radius or 0), float(minor_radius or 0)
            if R <= 0 or r <= 0:
                return self._result(False, "major_radius and minor_radius must be > 0", SwErrors.swInvalidParameter)
            if r > R:
                R, r = r, R
            cx, cy = self._xy_m(center if center is not None else [0, 0], unit)
            Rm, rm = self._units.to_meters(R, unit), self._units.to_meters(r, unit)
            a = math.radians(float(angle or 0))
            before = self._snapshot(sk)
            with direct_sketch(doc):
                e = doc.SketchManager.CreateEllipse(cx, cy, 0, cx + Rm * math.cos(a), cy + Rm * math.sin(a), 0,
                                                    cx - rm * math.sin(a), cy + rm * math.cos(a), 0)
            if e is None:
                return self._result(False, "SolidWorks did not create the ellipse.", SwErrors.swSketchError)
            return self._created(doc, sk, before, "Ellipse", {"major_radius": R, "minor_radius": r, "angle_deg": angle})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            logger.error(f"draw_ellipse error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"draw_ellipse error: {e}", SwErrors.swSketchError)

    def draw_spline(self, points: Optional[List[Any]] = None, closed: bool = False,
                    unit: Optional[str] = None) -> Dict:
        """Spline through points ([x, y] sketch or [x, y, z] world; world only in a 3D sketch)."""
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            pts = list(points or [])
            if len(pts) < 2:
                return self._result(False, "a spline needs at least 2 points", SwErrors.swInvalidParameter)
            xyz = [self._xyz_m(sk, p, unit) for p in pts]
            if closed:
                if len(xyz) < 3:
                    return self._result(False, "a closed spline needs at least 3 points", SwErrors.swInvalidParameter)
                if math.dist(xyz[0], xyz[-1]) > 1e-9:
                    xyz.append(xyz[0])
            flat = [c for p in xyz for c in p]
            before = self._snapshot(sk)
            with direct_sketch(doc):
                spl = doc.SketchManager.CreateSpline2(_dbl_array(flat), True)
            if spl is None:
                return self._result(False, "SolidWorks did not create the spline (points too close or collinear "
                                           "duplicates?).", SwErrors.swSketchError)
            return self._created(doc, sk, before, "Spline", {"points": len(pts), "closed": bool(closed)})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            logger.error(f"draw_spline error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"draw_spline error: {e}", SwErrors.swSketchError)

    def draw_sketch_point(self, point=None, unit: Optional[str] = None) -> Dict:
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            x, y, z = self._xyz_m(sk, point if point is not None else [0, 0], unit)
            with direct_sketch(doc):
                p = doc.SketchManager.CreatePoint(x, y, z)
            if p is None:
                return self._result(False, "SolidWorks did not create the point.", SwErrors.swSketchError)
            frame = None if self._sketch_is_3d(sk) else sketch_frame(doc)
            return self._result(True, "Sketch point created", SwErrors.swSuccess,
                                {"world_mm": self._to_world_mm(frame, frame is None, p)})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            return self._result(False, f"draw point error: {e}", SwErrors.swSketchError)

    def draw_line_3d(self, start, end, construction: bool = False, unit: Optional[str] = None) -> Dict:
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            a, b = self._xyz_m(sk, start, unit), self._xyz_m(sk, end, unit)
            if math.dist(a, b) < 1e-9:
                return self._result(False, "start and end are the same point", SwErrors.swInvalidParameter)
            before = self._snapshot(sk)
            with direct_sketch(doc):
                ln = doc.SketchManager.CreateLine(*a, *b)
            if ln is None:
                return self._result(False, "SolidWorks did not create the line.", SwErrors.swSketchError)
            if construction:
                try:
                    ln.ConstructionGeometry = True
                except Exception:
                    pass
            return self._created(doc, sk, before, "3D line", {"length_mm": round(math.dist(a, b) * 1000.0, 4)})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            return self._result(False, f"3D line error: {e}", SwErrors.swSketchError)

    def create_3d_sketch(self) -> Dict:
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if self.get_document_type(doc) not in ("Part", "Assembly"):
                return self._result(False, "3D sketches need a part or assembly", SwErrors.swInvalidDocumentType)
            sm = doc.SketchManager
            if get_attr_or_call(sm, "ActiveSketch") is not None:
                return self._result(False, "A sketch is already being edited; close_sketch first.", SwErrors.swSketchError)
            doc.ClearSelection2(True)
            sm.Insert3DSketch(True)
            sk = get_attr_or_call(sm, "ActiveSketch")
            if sk is None or not self._sketch_is_3d(sk):
                return self._result(False, "SolidWorks did not open a 3D sketch.", SwErrors.swSketchError)
            return self._result(True, "3D sketch opened. Draw with sketch_draw line/spline/point using world points "
                                      "[x, y, z]; close it with close_sketch.", SwErrors.swSuccess,
                                {"sketch_active": True, "is_3d": True})
        except Exception as e:
            return self._result(False, f"3D sketch error: {e}", SwErrors.swSketchError)

    # ---------------------------------------------------------------- edits
    def sketch_edit(self, action: str, entities: Optional[List[Any]] = None, model_entities: Optional[List[Any]] = None,
                    radius: Optional[float] = None, distance: Optional[float] = None, distance2: Optional[float] = None,
                    angle: Optional[float] = None, chamfer_type: str = "equal_distance",
                    both_directions: bool = False, chain: bool = True, cap_ends: bool = False,
                    construction: bool = False, reverse: bool = False, inner_loops: bool = True,
                    mirror_line: Optional[Any] = None, count: int = 2, spacing: Optional[float] = None,
                    count2: int = 1, spacing2: Optional[float] = None, direction_angle: float = 0.0,
                    direction2_angle: float = 90.0, center: Optional[Any] = None, total_angle: float = 360.0,
                    unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        if action not in EDIT_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(EDIT_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            sm = doc.SketchManager
            before = self._snapshot(sk)

            def pick(refs, what="entities"):
                if not refs:
                    raise ValueError(f"{action} needs {what}")
                resolved = self._resolve_sketch_entities(doc, sk, list(refs), unit)
                if not self._select_resolved(doc, resolved):
                    raise RuntimeError("could not select the sketch entities")
                return resolved

            if action == "convert":
                if not model_entities:
                    return self._result(False, "convert needs model_entities: [{\"edge\": [x, y, z]}, {\"face\": [...]}]",
                                        SwErrors.swInvalidParameter)
                sel_err = self._select_model_refs(list(model_entities), unit)
                if sel_err:
                    return sel_err
                ok = sm.SketchUseEdge3(bool(chain), bool(inner_loops))
                if not ok:
                    return self._result(False, "Convert Entities failed (SketchUseEdge3 returned False). Pick model "
                                               "edges or faces that are not in the sketch plane's own feature.",
                                        SwErrors.swSketchError)
                return self._created(doc, sk, before, "Convert entities")

            if action == "fillet":
                if radius is None or float(radius) <= 0:
                    return self._result(False, "fillet needs radius > 0", SwErrors.swInvalidParameter)
                done = 0
                for ref in (entities or []):
                    pick([ref], "entities: corner points {\"point\": [x, y]}")
                    with direct_sketch(doc):
                        if sm.CreateFillet(self._units.to_meters(float(radius), unit), _KEEP_CORNERS) is not None:
                            done += 1
                if not entities:
                    raise ValueError("fillet needs entities: corner points {\"point\": [x, y]}")
                res = self._created(doc, sk, before, "Sketch fillet", {"radius": radius, "corners": len(entities),
                                                                       "filleted": done})
                if res["success"] and done < len(entities):
                    res["message"] += f" ({len(entities) - done} corner(s) failed)"
                return res

            if action == "chamfer":
                ctype = _CHAMFER.get(str(chamfer_type).lower())
                if ctype is None:
                    return self._result(False, f"chamfer_type must be one of {list(_CHAMFER)}", SwErrors.swInvalidParameter)
                if distance is None or float(distance) <= 0:
                    return self._result(False, "chamfer needs distance > 0", SwErrors.swInvalidParameter)
                d1 = self._units.to_meters(float(distance), unit)
                if ctype == 0:
                    second = math.radians(float(angle if angle is not None else 45.0))
                elif ctype == 1:
                    second = self._units.to_meters(float(distance2 if distance2 is not None else distance), unit)
                else:
                    second = d1
                if not entities:
                    raise ValueError("chamfer needs entities: corner points {\"point\": [x, y]}")
                done = 0
                for ref in entities:
                    pick([ref])
                    with direct_sketch(doc):
                        if sm.CreateChamfer(ctype, d1, second) is not None:
                            done += 1
                return self._created(doc, sk, before, "Sketch chamfer", {"chamfered": done, "corners": len(entities)})

            if action == "offset":
                if distance is None or float(distance) == 0:
                    return self._result(False, "offset needs a non-zero distance", SwErrors.swInvalidParameter)
                pick(entities, "entities: segments {\"segment\": [x, y]}")
                d = self._units.to_meters(abs(float(distance)), unit) * (-1.0 if reverse else 1.0)
                with direct_sketch(doc):
                    ok = sm.SketchOffset2(d, bool(both_directions), bool(chain), int(bool(cap_ends)),
                                          int(bool(construction)), False)
                if not ok:
                    return self._result(False, "Offset failed (SketchOffset2 returned False; the offset may "
                                               "collapse the shape, try a smaller distance or reverse).",
                                        SwErrors.swSketchError)
                return self._created(doc, sk, before, "Offset", {"distance": distance, "reverse": bool(reverse),
                                                                 "both_directions": bool(both_directions)})

            if action in ("trim", "extend"):
                if not entities:
                    raise ValueError(f"{action} needs entities: {{\"segment\": [x, y]}} at the part to "
                                     + ("remove" if action == "trim" else "extend (the end nearest the pick)"))
                n_before = len(self._segments(sk))
                done = 0
                for ref in entities:
                    resolved = pick([ref])
                    x, y = resolved[0][2]
                    snap = self._snapshot(sk)
                    with direct_sketch(doc):
                        # SketchTrim returns False even when it trimmed: judge by the geometry instead.
                        if action == "trim":
                            sm.SketchTrim(0, x, y, 0)
                        else:
                            sm.SketchExtend(x, y, 0)
                    done += 1 if self._snapshot(sk) != snap else 0
                doc.ClearSelection2(True)
                after = self._segments(sk)
                new = self._new_segments(sk, before)
                if done == 0:
                    return self._result(False, f"{action.capitalize()} failed for every pick (nothing to "
                                               f"{action} to/at those points).", SwErrors.swSketchError)
                return self._result(True, f"{action.capitalize()}: {done} of {len(entities)} done; sketch has "
                                          f"{len(after)} segments (was {n_before})", SwErrors.swSuccess,
                                    {"done": done, "segments_before": n_before, "segments_after": len(after),
                                     "changed": self._describe(doc, sk, new), "sketch_status": self._sketch_status(sk)})

            if action == "mirror":
                if mirror_line is None:
                    return self._result(False, "mirror needs mirror_line: {\"segment\": [x, y]} of a line",
                                        SwErrors.swInvalidParameter)
                refs = list(entities or []) + [mirror_line]
                pick(refs)
                with direct_sketch(doc):
                    doc.SketchMirror()
                return self._created(doc, sk, before, "Mirror")

            if action == "linear_pattern":
                if spacing is None or float(spacing) == 0 or int(count) < 2 and int(count2) < 2:
                    return self._result(False, "linear_pattern needs count >= 2 (or count2 >= 2) and spacing",
                                        SwErrors.swInvalidParameter)
                pick(entities, "entities to pattern")
                sp1 = self._units.to_meters(float(spacing), unit)
                sp2 = self._units.to_meters(float(spacing2 if spacing2 is not None else spacing), unit)
                with direct_sketch(doc):
                    ok = sm.CreateLinearSketchStepAndRepeat(int(count), int(count2), sp1, sp2,
                                                            math.radians(float(direction_angle)),
                                                            math.radians(float(direction2_angle)),
                                                            "", False, False, False, False, False)
                if not ok:
                    return self._result(False, "Linear sketch pattern failed.", SwErrors.swSketchError)
                return self._created(doc, sk, before, "Linear sketch pattern",
                                     {"count": count, "count2": count2, "spacing": spacing})

            if action == "circular_pattern":
                if center is None or int(count) < 2:
                    return self._result(False, "circular_pattern needs center and count >= 2", SwErrors.swInvalidParameter)
                resolved = pick(entities, "entities to pattern")
                cx, cy = self._xy_m(center, unit)
                # The API places the pattern centre at ArcRadius / ArcAngle from the first selected entity's
                # reference point (the pick point of a segment, or the point itself).
                rx, ry = resolved[0][2]
                seg = resolved[0][1]
                try:
                    cp = get_attr_or_call(seg, "GetCenterPoint2")
                    if cp is not None:
                        rx, ry = float(get_attr_or_call(cp, "X")), float(get_attr_or_call(cp, "Y"))
                except Exception:
                    pass
                arc_r = math.hypot(rx - cx, ry - cy)
                arc_a = math.atan2(cy - ry, cx - rx)
                total = math.radians(float(total_angle))
                with direct_sketch(doc):
                    ok = sm.CreateCircularSketchStepAndRepeat(arc_r, arc_a, int(count), total, True, "",
                                                              False, False, False)
                if not ok:
                    return self._result(False, "Circular sketch pattern failed.", SwErrors.swSketchError)
                return self._created(doc, sk, before, "Circular sketch pattern",
                                     {"count": count, "total_angle": total_angle})
        except ValueError as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter)
        except Exception as e:
            logger.error(f"sketch_edit {action} error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"sketch_edit {action} error: {e}", SwErrors.swSketchError)
        return self._result(False, f"unhandled action {action}", SwErrors.swInvalidParameter)
