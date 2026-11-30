"""
Sketch constraints: geometric relations and driving dimensions in the active sketch
-------------------------------------------------------------------------------------
The draw_* tools write exact geometry with no relations or dimensions (AddToDB, see
core/sketch_guard.py), so sketches stay under-defined and only feature dimensions can be driven
with set_dimension. These tools add relations and driving sketch dimensions, or fully define a
sketch anchored to the origin, so the sketch becomes parametric.

Entities are picked by position in the active sketch:
  {"point": [x, y]}    the sketch point (end point, centre, ...) at x, y
  {"segment": [x, y]}  the sketch line/arc/circle passing nearest to x, y
  {"origin": true}     the model origin (the string "origin" is accepted too)
Two values are sketch-local x/y; three values are a world point on the sketch plane.
"""

import logging
import math
import traceback
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, null_dispatch
from ..core.sketch_guard import sketch_frame, sketch_to_world_mm

logger = logging.getLogger(__name__)

# swUserPreferenceToggle_e
_INPUT_DIM_ON_CREATE = 10                 # swInputDimValOnCreate: opens the modal Modify box
_OVERDEF_DIM_PROMPT = 100                 # swSketchOverdefiningDimsPromptToSetState: modal prompt
_OVERDEF_DIM_SET_DRIVEN = 101             # swSketchOverdefiningDimsSetDrivenByDefault

_STATUS = {1: "unknown", 2: "under_defined", 3: "fully_defined", 4: "over_defined", 5: "no_solution",
           6: "invalid_solution", 7: "autosolve_off"}

RELATIONS = {
    "coincident": "sgCOINCIDENT", "horizontal": "sgHORIZONTAL2D", "vertical": "sgVERTICAL2D",
    "tangent": "sgTANGENT", "concentric": "sgCONCENTRIC", "coradial": "sgCORADIAL", "equal": "sgSAMELENGTH",
    "parallel": "sgPARALLEL", "perpendicular": "sgPERPENDICULAR", "collinear": "sgCOLINEAR",
    "midpoint": "sgATMIDDLE", "symmetric": "sgSYMMETRIC", "fix": "sgFIXED", "merge": "sgMERGEPOINTS",
}

DIMENSION_KINDS = ("smart", "horizontal", "vertical", "diameter", "radius", "angle")

PICK_TOL_M = 0.0005  # how far (m) a pick may be from the entity it names


def _xy(p: Any) -> Tuple[float, float]:
    return float(get_attr_or_call(p, "X")), float(get_attr_or_call(p, "Y"))


def _seg_distance(seg: Any, q: Tuple[float, float]) -> float:
    """Distance (m, sketch plane) from q to a sketch segment; inf for types not handled."""
    try:
        stype = int(get_attr_or_call(seg, "GetType"))
    except Exception:
        return math.inf
    try:
        if stype == 0:  # line
            a = _xy(get_attr_or_call(seg, "GetStartPoint2"))
            b = _xy(get_attr_or_call(seg, "GetEndPoint2"))
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
            return math.hypot(q[0] - (a[0] + t * dx), q[1] - (a[1] + t * dy))
        if stype == 1:  # arc or circle
            c = _xy(get_attr_or_call(seg, "GetCenterPoint2"))
            r = float(get_attr_or_call(seg, "GetRadius"))
            return abs(math.hypot(q[0] - c[0], q[1] - c[1]) - r)
    except Exception:
        pass
    return math.inf


class SketchConstraintOperations:
    """Mixin: relations, sketch dimensions and fully-define for the active sketch."""

    # ---------------------------------------------------------------- helpers
    def _active_sketch(self):
        doc, err = self.get_active_doc()
        if err:
            return None, None, err
        sk = get_attr_or_call(doc.SketchManager, "ActiveSketch")
        if sk is None:
            return doc, None, self._result(
                False, "No sketch is being edited. Open one with create_sketch (or select it and call "
                       "create_sketch on it) first.", SwErrors.swSketchError)
        return doc, sk, None

    def _sketch_status(self, sk: Any) -> str:
        try:
            return _STATUS.get(int(get_attr_or_call(sk, "GetConstrainedStatus")), "unknown")
        except Exception:
            return "unknown"

    def _pick_xy_m(self, value: Any, unit: Optional[str]) -> Tuple[float, float]:
        if not isinstance(value, (list, tuple)) or len(value) not in (2, 3):
            raise ValueError(f"an entity position must be [x, y] (sketch) or [x, y, z] (world); got {value!r}")
        if len(value) == 3:
            x, y = self.world_point_to_sketch(list(value), unit)
        else:
            x, y = float(value[0]), float(value[1])
        return self._units.to_meters(x, unit), self._units.to_meters(y, unit)

    def _resolve_sketch_entities(self, doc: Any, sk: Any, entities: List[Any], unit: Optional[str]):
        """[(kind, com_object_or_None, (x, y) m)] for the entity references; raises ValueError."""
        if not entities:
            raise ValueError("entities is empty")
        segs = list(get_attr_or_call(sk, "GetSketchSegments") or [])
        pts = list(get_attr_or_call(sk, "GetSketchPoints2") or [])
        out = []
        for ref in entities:
            if (isinstance(ref, str) and ref.strip().lower() == "origin") or (isinstance(ref, dict) and ref.get("origin")):
                out.append(("origin", None, (0.0, 0.0)))
                continue
            if not isinstance(ref, dict) or len(ref) != 1 or not ({"point", "segment"} & set(ref)):
                raise ValueError(f"each entity is {{'point': [x, y]}}, {{'segment': [x, y]}} or {{'origin': true}}; "
                                 f"got {ref!r}")
            kind = "point" if "point" in ref else "segment"
            q = self._pick_xy_m(ref[kind], unit)
            if kind == "point":
                cands = [(math.hypot(_xy(p)[0] - q[0], _xy(p)[1] - q[1]), p) for p in pts]
            else:
                cands = [(_seg_distance(s, q), s) for s in segs]
            cands = [c for c in cands if c[0] <= PICK_TOL_M]
            if not cands:
                where = [round(self._units.from_meters(v, unit), 4) for v in q]
                raise ValueError(f"no sketch {kind} at {where} ({unit or 'session unit'}, within "
                                 f"{PICK_TOL_M * 1000:g} mm) in the active sketch")
            cands.sort(key=lambda c: c[0])
            out.append((kind, cands[0][1], q))
        return out

    def _select_resolved(self, doc: Any, resolved) -> bool:
        doc.ClearSelection2(True)
        for i, (kind, obj, _q) in enumerate(resolved):
            append = i > 0
            if kind == "origin":
                ok = doc.Extension.SelectByID2("Point1@Origin", "EXTSKETCHPOINT", 0, 0, 0, append, 0,
                                               null_dispatch(), 0)
            else:
                ok = obj.Select4(append, null_dispatch())
            if not ok:
                return False
        return True

    @contextmanager
    def _no_dimension_prompts(self):
        """Dimensions created through the API must not open the Modify box or the
        'make this dimension driven?' prompt: both are modal and block COM."""
        app = self._sw_app
        saved = {}
        for pref, val in ((_INPUT_DIM_ON_CREATE, False), (_OVERDEF_DIM_PROMPT, False), (_OVERDEF_DIM_SET_DRIVEN, True)):
            try:
                saved[pref] = bool(app.GetUserPreferenceToggle(pref))
                app.SetUserPreferenceToggle(pref, val)
            except Exception:
                pass
        try:
            yield
        finally:
            for pref, val in saved.items():
                try:
                    app.SetUserPreferenceToggle(pref, val)
                except Exception:
                    pass

    def _relation_count(self, sk: Any) -> Optional[int]:
        try:
            rm = get_attr_or_call(sk, "RelationManager")
            return int(get_attr_or_call(rm, "GetRelationsCount", 0))
        except Exception:
            return None

    def _sketch_feature(self, doc: Any, sk: Any) -> Any:
        """The ProfileFeature whose sketch is `sk` (ISketch has no route back to its feature)."""
        from ..core.com_compat import get_object_member
        try:
            sk_unk = sk._oleobj_.QueryInterface(__import__("pythoncom").IID_IUnknown)
        except Exception:
            sk_unk = None
        feat = get_object_member(doc, "FirstFeature")
        guard = 0
        while feat is not None and guard < 20000:
            guard += 1
            try:
                if str(get_attr_or_call(feat, "GetTypeName2")) in ("ProfileFeature", "3DProfileFeature"):
                    spec = get_attr_or_call(feat, "GetSpecificFeature2")
                    if spec is not None and sk_unk is not None and \
                            spec._oleobj_.QueryInterface(__import__("pythoncom").IID_IUnknown) == sk_unk:
                        return feat
            except Exception:
                pass
            feat = get_object_member(feat, "GetNextFeature")
        return None

    def _sketch_dims(self, sk: Any) -> List[Dict[str, Any]]:
        """Display dimensions owned by the active sketch's feature."""
        out = []
        try:
            doc, _ = self.get_active_doc()
            feat = self._sketch_feature(doc, sk)
            if feat is None:
                return out
            dd = get_attr_or_call(feat, "GetFirstDisplayDimension")
            guard = 0
            while dd is not None and guard < 2000:
                guard += 1
                dim = get_attr_or_call(dd, "GetDimension2", 0)
                if dim is not None:
                    out.append({"name": str(get_attr_or_call(dim, "FullName")),
                                "value_mm": round(float(get_attr_or_call(dim, "SystemValue")) * 1000.0, 6),
                                "driven": int(get_attr_or_call(dim, "DrivenState")) == 1})
                dd = get_attr_or_call(feat, "GetNextDisplayDimension", dd)
        except Exception as e:
            logger.debug(f"listing sketch dimensions failed: {e}")
        return out

    # ---------------------------------------------------------------- tools
    def add_sketch_relation(self, relation: str, entities: List[Any], unit: Optional[str] = None) -> Dict:
        """Add a geometric relation between entities of the active sketch."""
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            key = str(relation or "").strip().lower()
            if key not in RELATIONS:
                return self._result(False, f"relation must be one of: {', '.join(RELATIONS)}", SwErrors.swInvalidParameter)
            try:
                resolved = self._resolve_sketch_entities(doc, sk, entities, unit)
            except ValueError as ve:
                return self._result(False, f"add_sketch_relation: {ve}", SwErrors.swSelectionError)
            before_status, before_n = self._sketch_status(sk), self._relation_count(sk)
            if not self._select_resolved(doc, resolved):
                return self._result(False, "Could not select the sketch entities", SwErrors.swSelectionError)
            doc.SketchAddConstraints(RELATIONS[key])
            doc.ClearSelection2(True)
            after_status, after_n = self._sketch_status(sk), self._relation_count(sk)
            if before_n is not None and after_n is not None and after_n <= before_n:
                return self._result(
                    False, f"SolidWorks did not add a {key} relation between these {len(resolved)} entities "
                           "(wrong entity types or count for this relation, or it already exists).",
                    SwErrors.swSketchError, {"sketch_status": after_status})
            msg = f"Added {key} relation; sketch is {after_status.replace('_', ' ')}"
            if after_status == "over_defined":
                msg += " (OVER-DEFINED: remove a relation or dimension)"
            return self._result(after_status != "over_defined", msg,
                                SwErrors.swSuccess if after_status != "over_defined" else SwErrors.swSketchError,
                                {"relation": key, "sketch_status": after_status, "previous_status": before_status,
                                 "relations_count": after_n})
        except Exception as e:
            logger.error(f"add_sketch_relation error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"add_sketch_relation error: {e}", SwErrors.swSketchError)

    def add_sketch_dimension(self, kind: str = "smart", entities: Optional[List[Any]] = None,
                             value: Optional[float] = None, text_at: Optional[List[float]] = None,
                             unit: Optional[str] = None) -> Dict:
        """Add a driving dimension to entities of the active sketch, optionally setting its value."""
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            kind = str(kind or "smart").strip().lower()
            if kind not in DIMENSION_KINDS:
                return self._result(False, f"kind must be one of: {', '.join(DIMENSION_KINDS)}", SwErrors.swInvalidParameter)
            try:
                resolved = self._resolve_sketch_entities(doc, sk, entities or [], unit)
            except ValueError as ve:
                return self._result(False, f"add_sketch_dimension: {ve}", SwErrors.swSelectionError)
            if kind in ("diameter", "radius") and (len(resolved) != 1 or resolved[0][0] != "segment"):
                return self._result(False, f"a {kind} dimension takes one circle/arc: [{{'segment': [x, y]}}]",
                                    SwErrors.swInvalidParameter)
            if kind == "angle" and (len(resolved) != 2 or any(r[0] != "segment" for r in resolved)):
                return self._result(False, "an angle dimension takes two lines", SwErrors.swInvalidParameter)

            # Text position: given, or 10 mm beside the picked entities.
            if text_at is not None:
                tx, ty = self._pick_xy_m(text_at, unit)
            else:
                cx = sum(r[2][0] for r in resolved) / len(resolved)
                cy = sum(r[2][1] for r in resolved) / len(resolved)
                tx, ty = cx + 0.010, cy + 0.010
            frame = sketch_frame(doc)
            wx, wy, wz = ([c / 1000.0 for c in sketch_to_world_mm(frame, tx * 1000.0, ty * 1000.0)]
                          if frame else (tx, ty, 0.0))

            before = {d["name"] for d in self._sketch_dims(sk)}
            with self._no_dimension_prompts():
                if not self._select_resolved(doc, resolved):
                    return self._result(False, "Could not select the sketch entities", SwErrors.swSelectionError)
                fn = {"smart": "AddDimension2", "angle": "AddDimension2", "horizontal": "AddHorizontalDimension2",
                      "vertical": "AddVerticalDimension2", "diameter": "AddDiameterDimension2",
                      "radius": "AddRadialDimension2"}[kind]
                disp = getattr(doc, fn)(wx, wy, wz)
            doc.ClearSelection2(True)
            dim = get_attr_or_call(disp, "GetDimension2", 0) if disp is not None else None
            if dim is None:
                return self._result(False, f"SolidWorks did not create a {kind} dimension for these entities "
                                           "(check the entity types and count).", SwErrors.swSketchError)
            name = str(get_attr_or_call(dim, "FullName"))
            if int(get_attr_or_call(dim, "DrivenState")) == 1:  # over-defining: it came out driven
                try:
                    doc.ClearSelection2(True)
                    short_id = "@".join(name.split("@")[:2])
                    if doc.Extension.SelectByID2(short_id, "DIMENSION", 0, 0, 0, False, 0, null_dispatch(), 0):
                        doc.EditDelete()
                    doc.ClearSelection2(True)
                except Exception:
                    pass
                return self._result(False, f"That {kind} dimension would over-define the sketch (the geometry is "
                                           "already fixed by other relations/dimensions), so it was not kept.",
                                    SwErrors.swSketchError, {"sketch_status": self._sketch_status(sk)})
            if value is not None:
                v_m = self._units.to_meters(float(value), unit) if kind != "angle" else math.radians(float(value))
                # The sketch solves on the change; a rebuild here would end the sketch edit.
                try:
                    dim.SetSystemValue3(v_m, 1, null_dispatch())  # swSetValue_InThisConfiguration
                except Exception:
                    dim.SystemValue = v_m
                try:
                    doc.GraphicsRedraw2()
                except Exception:
                    pass
            sys_v = float(get_attr_or_call(dim, "SystemValue"))
            shown = round(math.degrees(sys_v), 6) if kind == "angle" else round(self._units.from_meters(sys_v, unit), 6)
            if value is not None and abs(shown - float(value)) > 1e-6 * max(1.0, abs(float(value))):
                return self._result(False, f"Dimension {name} was added but could not be set to {value} "
                                           f"(it reads {shown}); the sketch may not solve with that value.",
                                    SwErrors.swSketchError, {"name": name, "value": shown})
            status = self._sketch_status(sk)
            short = name.split("@")[0] + "@" + name.split("@")[1] if name.count("@") >= 2 else name
            return self._result(
                True, f"Added {kind} dimension {short} = {shown}{'°' if kind == 'angle' else ' ' + (unit or 'mm')}; "
                      f"sketch is {status.replace('_', ' ')}",
                SwErrors.swSuccess,
                {"name": short, "full_name": name, "value": shown, "kind": kind, "sketch_status": status,
                 "new": name not in before})
        except Exception as e:
            logger.error(f"add_sketch_dimension error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"add_sketch_dimension error: {e}", SwErrors.swSketchError)

    def fully_define_sketch(self, anchor_to_origin: bool = True) -> Dict:
        """
        Fully define the active sketch: SolidWorks' Fully Define Sketch (relations + dimensions), then,
        if the profile still floats, horizontal and vertical dimensions from the origin to the sketch
        point nearest it (or a coincident relation when that point is on the origin).
        """
        try:
            doc, sk, err = self._active_sketch()
            if err:
                return err
            before = self._sketch_status(sk)
            if before == "fully_defined":
                return self._result(True, "Sketch is already fully defined", SwErrors.swSuccess,
                                    {"sketch_status": before, "dimensions": self._sketch_dims(sk)})
            n_dims_before = len(self._sketch_dims(sk))
            doc.ClearSelection2(True)
            with self._no_dimension_prompts():
                ret = doc.SketchManager.FullyDefineSketch(True, True, 1023, True, 1, null_dispatch(), 1,
                                                          null_dispatch(), -1, -1)
                doc.ClearSelection2(True)
                sk = get_attr_or_call(doc.SketchManager, "ActiveSketch")
                anchored = None
                if anchor_to_origin and self._sketch_status(sk) == "under_defined":
                    anchored = self._anchor_to_origin(doc, sk)
            sk = get_attr_or_call(doc.SketchManager, "ActiveSketch")
            after = self._sketch_status(sk)
            dims = self._sketch_dims(sk)
            data = {"sketch_status": after, "previous_status": before, "fully_define_result": int(ret or 0),
                    "dimensions_added": max(0, len(dims) - n_dims_before), "dimensions": dims,
                    "anchored_to_origin": anchored}
            if after != "fully_defined":
                return self._result(False, f"Sketch is still {after.replace('_', ' ')} after Fully Define "
                                           f"(result code {ret}). Add the missing relations/dimensions with "
                                           "sketch_constrain (action relation / dimension).", SwErrors.swSketchError, data)
            return self._result(True, f"Sketch fully defined: {len(dims)} dimension(s), editable with set_dimension",
                                SwErrors.swSuccess, data)
        except Exception as e:
            logger.error(f"fully_define_sketch error: {e}\n{traceback.format_exc()}")
            return self._result(False, f"fully_define_sketch error: {e}", SwErrors.swSketchError)

    def _anchor_to_origin(self, doc: Any, sk: Any) -> Optional[str]:
        pts = list(get_attr_or_call(sk, "GetSketchPoints2") or [])
        if not pts:
            return None
        p = min(pts, key=lambda q: _xy(q)[0] ** 2 + _xy(q)[1] ** 2)
        px, py = _xy(p)
        frame = sketch_frame(doc)

        def world(x, y):
            return [c / 1000.0 for c in sketch_to_world_mm(frame, x * 1000.0, y * 1000.0)] if frame else [x, y, 0.0]

        def select_pair():
            doc.ClearSelection2(True)
            a = doc.Extension.SelectByID2("Point1@Origin", "EXTSKETCHPOINT", 0, 0, 0, False, 0, null_dispatch(), 0)
            return a and p.Select4(True, null_dispatch())

        if math.hypot(px, py) < 1e-9:
            if select_pair():
                doc.SketchAddConstraints("sgCOINCIDENT")
            doc.ClearSelection2(True)
            return "coincident"
        done = []
        if abs(px) > 1e-9 and select_pair():
            if doc.AddHorizontalDimension2(*world(px / 2.0, py - 0.008)) is not None:
                done.append("horizontal")
        if abs(py) > 1e-9 and select_pair():
            if doc.AddVerticalDimension2(*world(px - 0.008, py / 2.0)) is not None:
                done.append("vertical")
        if abs(px) <= 1e-9 or abs(py) <= 1e-9:
            # On an axis: one distance plus a vertical/horizontal relation to the origin.
            if select_pair():
                doc.SketchAddConstraints("sgVERTICALPOINTS2D" if abs(px) <= 1e-9 else "sgHORIZONTALPOINTS2D")
                done.append("vertical points" if abs(px) <= 1e-9 else "horizontal points")
        doc.ClearSelection2(True)
        return " + ".join(done) or None
