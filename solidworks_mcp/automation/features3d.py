"""
3D part features, reference geometry, curves and direct editing
----------------------------------------------------------------
loft, sweep (profile + path), rib, draft, cosmetic thread, reference axis/point/coordinate system,
split/delete bodies, helix/spiral, split line, projected/composite/XYZ curves, wrap, delete/move face.
Requested in the 30 Nov feature reports. Sketches are named (e.g. 'Sketch2'); model entities use the
same references as measure_entities ({"face": [x, y, z]}, {"plane": "Front"}, ...).

Every builder reports the created feature, the change in solid volume and body count, and fails (with
nothing left behind where possible) when SolidWorks did not build the feature.
"""

import logging
import math
import traceback
from typing import Any, Callable, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, null_dispatch
from ..core.post_conditions import capture_pre_mutation_state, verify_mutation_post_condition

logger = logging.getLogger(__name__)

_SW_FM_SWEEP, _SW_FM_SWEEP_CUT = 17, 18
_WRAP = {"emboss": 0, "deboss": 1, "engrave": 1, "scribe": 2}
_HELIX_DEF = {"pitch_revolutions": 0, "height_revolutions": 1, "height_pitch": 2, "spiral": 3}


def _null_var():
    return win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)


class Feature3DOperations:
    """Mixin: loft, sweep, rib, draft, threads, reference geometry, bodies, curves, wrap, face edits."""

    # ---------------------------------------------------------------- helpers
    def _part_doc(self):
        doc, err = self.get_active_doc()
        if err:
            return None, err
        if self.get_document_type(doc) != "Part":
            return None, self._result(False, "This tool needs a part document.", SwErrors.swInvalidDocumentType)
        if get_attr_or_call(doc, "GetActiveSketch2") is not None:
            return None, self._result(False, "A sketch is still being edited: close_sketch first.", SwErrors.swSketchError)
        return doc, None

    def _volume_and_bodies(self, doc) -> tuple:
        vol, n = None, 0
        try:
            bodies = list(doc.GetBodies2(0, True) or [])
            n = len(bodies)
            vol = 0.0
            for b in bodies:
                mp = b.GetMassProperties(1.0)
                vol += float(mp[3])
            vol *= 1e9
        except Exception:
            pass
        return vol, n

    def _select_sketch(self, doc, name: str, append: bool, mark: int) -> bool:
        if not name:
            return False
        for kind in ("SKETCH", "3DSKETCH"):
            if doc.Extension.SelectByID2(str(name), kind, 0, 0, 0, append, mark, _null_var(), 0):
                return True
        return False

    def _feature_by_name(self, doc, name: str):
        try:
            return doc.FeatureByName(str(name))
        except Exception:
            return None

    def _feature_names(self, doc) -> List[str]:
        out = []
        f = get_attr_or_call(doc, "FirstFeature")
        guard = 0
        while f is not None and guard < 50000:
            guard += 1
            try:
                out.append(str(get_attr_or_call(f, "Name")))
            except Exception:
                pass
            f = get_attr_or_call(f, "GetNextFeature")
        return out

    def _last_feature(self, doc):
        try:
            return doc.FeatureByPositionReverse(0)
        except Exception:
            return None

    def _run_feature(self, doc, what: str, build: Callable[[], Any], fail_hint: str = "",
                     extra: Optional[Dict] = None, expect_volume: Optional[str] = None,
                     subfeature: bool = False, reselect: Optional[Callable[[], Optional[Dict]]] = None) -> Dict:
        """Build a feature and report it. build() returns the feature, True/False, or None."""
        pre = capture_pre_mutation_state(doc)
        names_before = set(self._feature_names(doc))
        v0, n0 = self._volume_and_bodies(doc)
        if reselect is not None:
            # capture_pre_mutation_state clears some selections (solid bodies): select again now.
            sel_err = reselect()
            if sel_err:
                return sel_err
        ret = build()
        try:
            doc.ClearSelection2(True)
        except Exception:
            pass
        feat = ret if (ret is not None and not isinstance(ret, bool)) else None
        if feat is None:
            # Methods that return nothing (Jog, helix, ...): find the new top-level feature by name. Not "the
            # last feature": sheet-metal parts keep Flat-Pattern at the end of the tree.
            new = [n for n in self._feature_names(doc) if n not in names_before]
            if new:
                feat = self._feature_by_name(doc, new[-1])
        if feat is None:
            return self._result(False, f"SolidWorks did not create the {what}." + (f" {fail_hint}" if fail_hint else ""),
                                SwErrors.swFeatureError, extra or {})
        try:
            doc.EditRebuild3()
        except Exception:
            pass
        # Sub-features (a cosmetic thread sits under its hole feature) do not raise the top-level count, so
        # check instead that the returned feature is really in the tree (a shut-off surface came back named
        # but was not in the tree).
        name = str(get_attr_or_call(feat, "Name"))
        if subfeature:
            ok, msg, diag = (self._feature_by_name(doc, name) is not None), "the feature is not in the feature tree", None
        else:
            ok, msg, diag = verify_mutation_post_condition(doc, feat, pre, "feature")
        if not ok:
            return self._result(False, f"{what} '{name}' failed verification: {msg}", SwErrors.swFeatureError, diag)
        v1, n1 = self._volume_and_bodies(doc)
        data = dict(extra or {})
        data.update({"feature_name": name, "feature_type": str(get_attr_or_call(feat, "GetTypeName2")),
                     "bodies_before": n0, "bodies_after": n1})
        dv = None
        if v0 is not None and v1 is not None:
            dv = round(v1 - v0, 3)
            data.update({"volume_mm3": round(v1, 3), "volume_change_mm3": dv})
        if expect_volume == "add" and dv is not None and dv <= 1e-6:
            data["warning"] = "the solid volume did not increase"
        if expect_volume == "remove" and dv is not None and dv >= -1e-6:
            data["warning"] = "the solid volume did not decrease (the cut removed nothing)"
        msg = f"{what} created: {name}" + (f" (volume change {dv:+.3f} mm3, bodies {n0}->{n1})" if dv is not None else "")
        if data.get("warning"):
            msg += f" WARNING: {data['warning']}"
        return self._result(True, msg, SwErrors.swSuccess, data)

    def _err(self, e: Exception, what: str) -> Dict:
        logger.error(f"{what} error: {e}\n{traceback.format_exc()}")
        return self._result(False, f"{what} error: {e}", SwErrors.swFeatureError)

    # ---------------------------------------------------------------- loft / sweep
    def loft(self, profiles: List[str], guides: Optional[List[str]] = None, cut: bool = False, merge: bool = True,
             closed: bool = False, thin_thickness: Optional[float] = None, unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            if not profiles or len(profiles) < 2:
                return self._result(False, "loft needs at least two profile sketches (in order)", SwErrors.swInvalidParameter)
            doc.ClearSelection2(True)
            for i, p in enumerate(profiles):
                if not self._select_sketch(doc, p, i > 0, 1):
                    return self._result(False, f"profile sketch '{p}' not found", SwErrors.swSelectionError)
            for g in guides or []:
                if not self._select_sketch(doc, g, True, 2):
                    return self._result(False, f"guide sketch '{g}' not found", SwErrors.swSelectionError)
            fm = doc.FeatureManager
            thin = thin_thickness is not None and float(thin_thickness) > 0
            t = self._units.to_meters(float(thin_thickness or 0), unit)

            def build():
                if cut:
                    return fm.InsertCutBlend(bool(closed), True, False, 1.0, 0, 0, thin, t, t, 0, True, True)
                return fm.InsertProtrusionBlend2(bool(closed), True, False, 1.0, 0, 0, 1.0, 1.0, False, False,
                                                 thin, t, t, 0, bool(merge), True, True, 0)
            return self._run_feature(doc, "Cut-Loft" if cut else "Loft", build,
                                     "Profiles must be closed (or all open for a thin/surface loft) and not intersect; "
                                     "pass them in order along the loft.",
                                     {"profiles": profiles, "guides": guides or []}, "remove" if cut else "add")
        except Exception as e:
            return self._err(e, "loft")

    def sweep(self, profile: str, path: str, guides: Optional[List[str]] = None, cut: bool = False,
              merge: bool = True) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            # Selection marks: profile 1, path 4, guide curves 2. (ISweepFeatureData.Profile/Path are not
            # set under late binding, so CreateDefinition built nothing.)
            doc.ClearSelection2(True)
            if not self._select_sketch(doc, profile, False, 1):
                return self._result(False, f"profile sketch '{profile}' not found", SwErrors.swSelectionError)
            if not self._select_sketch(doc, path, True, 4):
                return self._result(False, f"path sketch '{path}' not found", SwErrors.swSelectionError)
            for g in guides or []:
                if not self._select_sketch(doc, g, True, 2):
                    return self._result(False, f"guide sketch '{g}' not found", SwErrors.swSelectionError)
            fm = doc.FeatureManager

            def build():
                if cut:
                    return fm.InsertCutSwept5(False, False, 0, False, False, 0, 0, False, 0.0, 0.0, 0, 0, True, True,
                                              0.0, True, False, False, False, False, 0.0, 0)
                return fm.InsertProtrusionSwept4(False, False, 0, False, False, 0, 0, False, 0.0, 0.0, 0, 0,
                                                 bool(merge), True, True, 0.0, True, False, 0.0, 0)
            return self._run_feature(doc, "Cut-Sweep" if cut else "Sweep", build,
                                     "The profile must be a closed sketch, the path an open or closed curve that "
                                     "starts on the profile plane, and the result must not self-intersect.",
                                     {"profile": profile, "path": path}, "remove" if cut else "add")
        except Exception as e:
            return self._err(e, "sweep")

    # ---------------------------------------------------------------- rib / draft / thread
    def rib(self, sketch: str, thickness: float, both_sides: bool = True, flip_side: bool = False,
            flip_material: bool = False, normal_to_sketch: bool = False, draft_angle: float = 0.0,
            unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            if not thickness or float(thickness) <= 0:
                return self._result(False, "thickness must be > 0", SwErrors.swInvalidParameter)
            doc.ClearSelection2(True)
            if not self._select_sketch(doc, sketch, False, 0):
                return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
            t = self._units.to_meters(float(thickness), unit)
            fm = doc.FeatureManager
            drafted = bool(draft_angle)
            return self._run_feature(doc, "Rib", lambda: fm.InsertRib(
                bool(both_sides), bool(flip_side), t, 0, bool(flip_material), drafted, False,
                math.radians(float(draft_angle or 0)), bool(normal_to_sketch), False),
                "The rib sketch must be an open contour whose extension meets the body; try flip_material=true.",
                {"thickness": thickness}, "add")
        except Exception as e:
            return self._err(e, "rib")

    def draft(self, neutral: Dict[str, Any], faces: List[Dict[str, Any]], angle: float,
              flip: bool = False, unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            if not faces:
                return self._result(False, "draft needs faces", SwErrors.swInvalidParameter)
            sel = self._select_model_refs([neutral] + list(faces), unit, marks=[1] + [2] * len(faces))
            if sel:
                return sel
            fm = doc.FeatureManager
            return self._run_feature(doc, "Draft", lambda: fm.InsertMultiFaceDraft(
                math.radians(float(angle)), bool(flip), False, 0, False, False),
                "The neutral plane/face must cross the faces to draft; try flip=true.",
                {"angle_deg": angle, "faces": len(faces)})
        except Exception as e:
            return self._err(e, "draft")

    def cosmetic_thread(self, edge: List[float], diameter: float, depth: Optional[float] = None,
                        through: bool = False, note: str = "", unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            sel = self._select_model_refs([{"edge": edge}], unit)
            if sel:
                return sel
            d = self._units.to_meters(float(diameter), unit)
            dep = self._units.to_meters(float(depth or 0), unit)
            end = 2 if through else 0  # swCosmeticThreadType_e: 0 blind, 1 up to next, 2 through
            fm = doc.FeatureManager

            def build():
                try:
                    return fm.InsertCosmeticThread3(0, "", "", d, end, dep, note or "")
                except Exception:
                    return fm.InsertCosmeticThread2(end, dep, d, note or "")
            return self._run_feature(doc, "Cosmetic thread", build,
                                     "Pick the circular edge where the thread starts.", {"diameter": diameter},
                                     subfeature=True)
        except Exception as e:
            return self._err(e, "cosmetic thread")

    def thread(self, edge: List[float], type: str = "Metric Die", size: str = "M10x1.5", depth: Optional[float] = None,
               cut: bool = True, reverse: bool = False, unit: Optional[str] = None) -> Dict:
        """Modelled helical thread (Thread feature) starting at a circular edge: type 'Metric Die' (external,
        on a shaft) or 'Metric Tap' (internal, in a hole); size from the thread profile library (e.g. 'M10x1.5')."""
        try:
            doc, err = self._part_doc()
            if err:
                return err
            sel = self._select_model_refs([{"edge": edge}], unit)
            if sel:
                return sel
            sm = doc.SelectionManager
            ed = sm.GetSelectedObject6(1, -1)
            doc.ClearSelection2(True)
            fm = doc.FeatureManager
            from .assembly_tools import set_prop

            def build():
                td = fm.CreateDefinition(87)  # swFmSweepThread
                get_attr_or_call(td, "InitializeThreadData")
                set_prop(td, "Edge", ed)
                set_prop(td, "Type", str(type))
                set_prop(td, "Size", str(size))
                set_prop(td, "ThreadMethod", 0 if cut else 1)  # swThreadMethod_Cut / _Extrude
                if depth:
                    set_prop(td, "EndCondition", 0)  # blind
                    set_prop(td, "BlindDepth", self._units.to_meters(float(depth), unit))
                set_prop(td, "ReverseDirection", bool(reverse))
                return fm.CreateFeature(td)
            return self._run_feature(doc, "Thread", build,
                                     "Pick the circular start edge; type/size must exist in the thread profile library "
                                     "(e.g. 'Metric Die' M10x1.5 on a 10 mm shaft, 'Metric Tap' in a tapped hole).",
                                     {"type": type, "size": size}, "remove" if cut else "add")
        except Exception as e:
            return self._err(e, "thread")

    # ---------------------------------------------------------------- reference geometry
    def reference_geometry(self, kind: str, references: Optional[List[Dict[str, Any]]] = None,
                           origin: Optional[List[float]] = None, rotation_deg: Optional[List[float]] = None,
                           unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            kind = str(kind or "").lower()
            fm = doc.FeatureManager
            if kind == "axis":
                if not references:
                    return self._result(False, "axis needs references: a cylindrical face, an edge, two planes or "
                                               "two points", SwErrors.swInvalidParameter)
                sel = self._select_model_refs(list(references), unit)
                if sel:
                    return sel
                return self._run_feature(doc, "Reference axis", lambda: doc.InsertAxis2(True),
                                         "Use a cylindrical/conical face, a straight edge, two planes, or two vertices.")
            if kind == "point":
                if not references:
                    return self._result(False, "point needs references (a vertex, edge, face or arc)",
                                        SwErrors.swInvalidParameter)
                sel = self._select_model_refs(list(references), unit)
                if sel:
                    return sel
                def build():
                    # swRefPointType_e: 3 centre of arc edge, 4 face centre, 6 intersection, 7 sketch point.
                    for ptype in (3, 4, 6, 7):
                        r = fm.InsertReferencePoint(ptype, 0, 0.0, 1)
                        if r:
                            return r[0] if isinstance(r, (list, tuple)) else r
                    return None
                return self._run_feature(doc, "Reference point", build,
                                         "Select an arc/circular edge (centre), a face (centroid) or two entities "
                                         "(intersection).")
            if kind == "coordinate_system":
                o = [self._units.to_meters(float(c), unit) for c in (origin or [0, 0, 0])]
                rot = [math.radians(float(c)) for c in (rotation_deg or [0, 0, 0])]
                doc.ClearSelection2(True)
                return self._run_feature(doc, "Coordinate system", lambda: fm.CreateCoordinateSystemUsingNumericalValues(
                    True, o[0], o[1], o[2], bool(any(rot)), rot[0], rot[1], rot[2]))
            return self._result(False, "kind must be axis, point or coordinate_system", SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, "reference geometry")

    # ---------------------------------------------------------------- bodies
    def _intersect_bodies(self, doc, bodies, planes, surfaces, regions, exclude, merge, consume, cap) -> Dict:
        """Insert > Features > Intersect: solid regions from solids, surfaces and planes that cross."""
        kinds = {"intersecting": 0, "internal": 1, "both": 2}
        if str(regions).lower() not in kinds:
            return self._result(False, f"regions must be one of {list(kinds)}", SwErrors.swInvalidParameter)
        solids = list(doc.GetBodies2(0, True) or [])
        bad = [b for b in bodies or [] if b < 1 or b > len(solids)]
        if bad:
            return self._result(False, f"body index out of range {bad} (1..{len(solids)})", SwErrors.swInvalidParameter)
        picks = [("SOLIDBODY", str(get_attr_or_call(solids[b - 1], "Name"))) for b in bodies or []]
        sheets = {}
        for sb in list(doc.GetBodies2(1, True) or []):
            bname = str(get_attr_or_call(sb, "Name"))
            sheets[bname.lower()] = bname
            for ft in list(get_attr_or_call(sb, "GetFeatures") or []):
                sheets.setdefault(str(get_attr_or_call(ft, "Name")).lower(), bname)
        for s in surfaces or []:
            if str(s).lower() not in sheets:
                return self._result(False, f"no surface body '{s}' (surface bodies: {sorted(set(sheets.values()))})",
                                    SwErrors.swSelectionError)
            picks.append(("SURFACEBODY", sheets[str(s).lower()]))
        picks += [("PLANE", str(p)) for p in planes or []]
        if len(picks) < 2:
            return self._result(False, "intersect needs at least two of: bodies (1-based solid bodies), surfaces (surface "
                                       "body or feature names), planes (names)", SwErrors.swInvalidParameter)

        def select():
            doc.ClearSelection2(True)
            for i, (kind, name) in enumerate(picks):
                if not doc.Extension.SelectByID2(name, kind, 0, 0, 0, i > 0, 0, _null_var(), 0):
                    return self._result(False, f"could not select {kind.lower()} '{name}'", SwErrors.swSelectionError)
            return None

        found: List[Dict[str, Any]] = []
        wrong: List[int] = []

        def build():
            fm = doc.FeatureManager  # one object for both calls: PostIntersect on another one returns nothing
            res = fm.PreIntersect2(bool(cap), kinds[str(regions).lower()])
            for b in list(res or []):
                mp = list(get_attr_or_call(b, "GetMassProperties", 1.0) or [])
                found.append({"region": len(found) + 1, "volume_mm3": round(mp[3] * 1e9, 3) if len(mp) > 3 else None,
                              "center_mm": [round(c * 1000.0, 3) for c in mp[:3]]})
            doc.ClearSelection2(True)
            wrong.extend(x for x in exclude or [] if x < 1 or x > len(found))
            skip = [(i + 1) in (exclude or []) for i in range(len(found))]
            if not found or wrong or all(skip):
                return None
            flags = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BOOL, skip)
            return fm.PostIntersect(flags, bool(merge), bool(consume))

        err = select()
        if err:
            return err
        res = self._run_feature(doc, "Intersect", build, "The picked bodies, surfaces and planes must cross and close at "
                                "least one volume.", {"action": "intersect", "regions": found}, reselect=select)
        if wrong:
            return self._result(False, f"exclude {wrong} is out of range: there are {len(found)} regions",
                                SwErrors.swInvalidParameter, {"regions": found})
        return res

    def body_edit(self, action: str, bodies: Optional[List[int]] = None, tool: Optional[Dict[str, Any]] = None,
                  unit: Optional[str] = None, planes: Optional[List[str]] = None, surfaces: Optional[List[str]] = None,
                  regions: str = "intersecting", exclude: Optional[List[int]] = None, merge: bool = True,
                  consume: bool = False, cap: bool = False) -> Dict:
        """action delete / keep: bodies are 1-based indexes (list_topology kind=bodies).
        action split: cut every solid body with `tool` (a plane or planar face).
        action intersect: solid regions from bodies, surfaces and planes that cross."""
        try:
            doc, err = self._part_doc()
            if err:
                return err
            action = str(action or "").lower()
            all_bodies = list(doc.GetBodies2(0, True) or [])
            if action in ("delete", "keep"):
                if not bodies:
                    return self._result(False, f"{action} needs bodies (1-based indexes)", SwErrors.swInvalidParameter)
                bad = [b for b in bodies if b < 1 or b > len(all_bodies)]
                if bad:
                    return self._result(False, f"body index out of range {bad} (1..{len(all_bodies)})",
                                        SwErrors.swInvalidParameter)
                names = [str(get_attr_or_call(all_bodies[b - 1], "Name")) for b in bodies]

                def select_bodies():
                    doc.ClearSelection2(True)
                    for i, bname in enumerate(names):
                        if not doc.Extension.SelectByID2(bname, "SOLIDBODY", 0, 0, 0, i > 0, 0, _null_var(), 0):
                            return self._result(False, f"could not select body '{bname}'", SwErrors.swSelectionError)
                    return None
                err0 = select_bodies()
                if err0:
                    return err0
                fm = doc.FeatureManager
                return self._run_feature(doc, "Delete/Keep Body", lambda: fm.InsertDeleteBody2(action == "keep"),
                                         extra={"action": action, "bodies": bodies, "body_names": names},
                                         reselect=select_bodies)
            if action == "split":
                if not tool:
                    return self._result(False, "split needs tool: a plane or planar face reference", SwErrors.swInvalidParameter)
                sel = self._select_model_refs([tool], unit)
                if sel:
                    return sel
                fm = doc.FeatureManager

                def build():
                    res = get_attr_or_call(fm, "PreSplitBody2")  # no-argument method: a property under late binding
                    new_bodies = list(res or [])
                    if not new_bodies:
                        return None
                    # The three arrays must have one entry per body: null origin = default, "" = keep in this part.
                    doc.ClearSelection2(True)
                    arr = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, new_bodies)
                    origins = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [None] * len(new_bodies))
                    paths = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, [""] * len(new_bodies))
                    return fm.PostSplitBody2(arr, False, origins, paths, "")
                return self._run_feature(doc, "Split body", build, "The tool must cut through at least one body.",
                                         {"action": "split"})
            if action == "intersect":
                return self._intersect_bodies(doc, bodies, planes, surfaces, regions, exclude, merge, consume, cap)
            return self._result(False, "action must be delete, keep, split or intersect", SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, "body_edit")

    # ---------------------------------------------------------------- curves
    def curve(self, kind: str, sketch: Optional[str] = None, faces: Optional[List[Dict[str, Any]]] = None,
              edges: Optional[List[Dict[str, Any]]] = None, points: Optional[List[List[float]]] = None,
              height: Optional[float] = None, pitch: Optional[float] = None, revolutions: Optional[float] = None,
              clockwise: bool = False, reverse: bool = False, start_angle: float = 0.0,
              taper_angle: float = 0.0, unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            kind = str(kind or "").lower()
            if kind in ("helix", "spiral"):
                if not sketch:
                    return self._result(False, "helix needs sketch: a sketch holding one circle (the base diameter)",
                                        SwErrors.swInvalidParameter)
                doc.ClearSelection2(True)
                if not self._select_sketch(doc, sketch, False, 0):
                    return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                if kind == "spiral":
                    if not pitch or not revolutions:
                        return self._result(False, "spiral needs pitch and revolutions", SwErrors.swInvalidParameter)
                    hdef, h = _HELIX_DEF["spiral"], 0.0
                    p = self._units.to_meters(float(pitch), unit)
                    rev = float(revolutions)
                else:
                    given = [v is not None for v in (height, pitch, revolutions)]
                    if sum(given) < 2:
                        return self._result(False, "helix needs two of height, pitch and revolutions",
                                            SwErrors.swInvalidParameter)
                    h = self._units.to_meters(float(height or 0), unit)
                    p = self._units.to_meters(float(pitch or 0), unit)
                    rev = float(revolutions or 0)
                    if height is None:
                        hdef = _HELIX_DEF["pitch_revolutions"]
                        h = p * rev
                    elif pitch is None:
                        hdef = _HELIX_DEF["height_revolutions"]
                        p = h / rev if rev else 0
                    else:
                        hdef = _HELIX_DEF["height_pitch"]
                        rev = h / p if p else 0
                tapered = bool(taper_angle)
                return self._run_feature(doc, "Helix" if kind == "helix" else "Spiral", lambda: doc.InsertHelix(
                    bool(reverse), bool(clockwise), tapered, False, hdef, h, p, rev,
                    math.radians(float(taper_angle or 0)), math.radians(float(start_angle or 0))),
                    "The sketch must contain exactly one circle.",
                    {"height_mm": round(h * 1000, 4), "pitch_mm": round(p * 1000, 4), "revolutions": rev})
            if kind in ("split_line", "projected"):
                if not sketch or not faces:
                    return self._result(False, f"{kind} needs sketch and faces", SwErrors.swInvalidParameter)
                # Split line marks (API help): faces 1, sketch to project 4. Projected curve: no marks.
                mk = (1, 4) if kind == "split_line" else (0, 0)
                sel = self._select_model_refs(list(faces), unit, marks=[mk[0]] * len(faces))
                if sel:
                    return sel
                if not self._select_sketch(doc, sketch, True, mk[1]):
                    return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                if kind == "split_line":
                    return self._run_feature(doc, "Split line", lambda: doc.InsertSplitLineProject(bool(reverse), True),
                                             "The sketch must project onto the faces (a sketch plane facing them).",
                                             {"faces": len(faces)})
                def build_proj():
                    # The default direction is along the sketch normal; when the faces lie the other way
                    # nothing is created, so try the opposite direction with the same selection.
                    f = doc.InsertProjectedSketch2(1 if reverse else 0)
                    if f is None:
                        f = doc.InsertProjectedSketch2(0 if reverse else 1)
                    return f
                return self._run_feature(doc, "Projected curve", build_proj,
                                         "The sketch must project onto the faces (sketch plane facing them).")
            if kind == "composite":
                if not edges:
                    return self._result(False, "composite needs edges (connected)", SwErrors.swInvalidParameter)
                sel = self._select_model_refs(list(edges), unit, marks=[1] * len(edges))  # mark 1 (API help)
                if sel:
                    return sel
                return self._run_feature(doc, "Composite curve", lambda: get_attr_or_call(doc, "InsertCompositeCurve"),
                                         "The edges must connect end to end.")
            if kind == "xyz":
                if not points or len(points) < 2:
                    return self._result(False, "xyz needs at least two points [x, y, z]", SwErrors.swInvalidParameter)

                def build():
                    get_attr_or_call(doc, "InsertCurveFileBegin")  # no-argument methods read as properties
                    for pnt in points:
                        doc.InsertCurveFilePoint(*[self._units.to_meters(float(c), unit) for c in pnt])
                    return get_attr_or_call(doc, "InsertCurveFileEnd")
                return self._run_feature(doc, "Curve through XYZ points", build, extra={"points": len(points)})
            return self._result(False, "kind must be helix, spiral, split_line, projected, composite or xyz",
                                SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, "curve")

    # ---------------------------------------------------------------- wrap / faces
    def wrap(self, sketch: str, face: Dict[str, Any], type: str = "emboss", depth: float = 1.0,
             reverse: bool = False, unit: Optional[str] = None) -> Dict:
        try:
            doc, err = self._part_doc()
            if err:
                return err
            wt = _WRAP.get(str(type).lower())
            if wt is None:
                return self._result(False, f"type must be one of {list(_WRAP)}", SwErrors.swInvalidParameter)
            sel = self._select_model_refs([face], unit, marks=[1])  # faces 1, sketch 4 (API help)
            if sel:
                return sel
            if not self._select_sketch(doc, sketch, True, 4):
                return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
            d = self._units.to_meters(float(depth or 0), unit)
            fm = doc.FeatureManager

            def build():
                try:
                    return fm.InsertWrapFeature2(wt, d, bool(reverse), 1, 10)
                except Exception:
                    return fm.InsertWrapFeature(wt, d, bool(reverse))
            return self._run_feature(doc, "Wrap", build,
                                     "The sketch must be closed contours on a plane tangent/parallel to the face; "
                                     "the face must be cylindrical, conical or planar.",
                                     {"type": type, "depth": depth},
                                     {"emboss": "add", "deboss": "remove", "engrave": "remove"}.get(str(type).lower()))
        except Exception as e:
            return self._err(e, "wrap")

    def face_edit(self, action: str, faces: List[Dict[str, Any]], distance: Optional[float] = None,
                  translate: Optional[List[float]] = None, patch: str = "patch", reverse: bool = False,
                  unit: Optional[str] = None, targets: Optional[List[Dict[str, Any]]] = None) -> Dict:
        """action delete: delete faces (patch / fill / none). action offset: move faces by distance along
        their normals. action translate: move faces by a vector. action replace: replace faces by the surface
        faces in targets."""
        try:
            doc, err = self._part_doc()
            if err:
                return err
            action = str(action or "").lower()
            if not faces:
                return self._result(False, "face_edit needs faces", SwErrors.swInvalidParameter)
            if action == "replace":
                if not targets:
                    return self._result(False, "replace needs targets: faces of the replacement surface body",
                                        SwErrors.swInvalidParameter)
                sel = self._select_model_refs(list(faces) + list(targets), unit,
                                              marks=[1] * len(faces) + [2] * len(targets))
                if sel:
                    return sel
                return self._run_feature(doc, "Replace face", lambda: get_attr_or_call(doc, "InsertFeatureReplaceFace"),
                                         "The replacement surface must be a surface body that covers the whole face and "
                                         "meets the neighbouring faces when they are extended.",
                                         {"faces": len(faces), "targets": len(targets)})
            sel = self._select_model_refs(list(faces), unit, marks=[0 if action == "delete" else 1] * len(faces))
            if sel:
                return sel
            if action == "delete":
                opt = {"none": 0, "delete": 0, "patch": 1, "fill": 2, "fill_tangent": 3}.get(str(patch).lower(), 1)
                return self._run_feature(doc, "Delete face", lambda: doc.Extension.InsertDeleteFace(opt),
                                         "With patch the surrounding faces must be able to close the gap; try fill.",
                                         {"faces": len(faces), "patch": patch})
            fm = doc.FeatureManager
            if action == "offset":
                if distance is None:
                    return self._result(False, "offset needs distance", SwErrors.swInvalidParameter)
                d = self._units.to_meters(abs(float(distance)), unit)
                rev = bool(reverse) ^ (float(distance) < 0)
                return self._run_feature(doc, "Move face (offset)", lambda: fm.InsertMoveFace3(
                    0, rev, 0.0, d, _null_var(), _null_var(), 0, 0.0), extra={"distance": distance})
            if action == "translate":
                if not translate or len(translate) != 3:
                    return self._result(False, "translate needs [dx, dy, dz]", SwErrors.swInvalidParameter)
                v = [self._units.to_meters(float(c), unit) for c in translate]
                L = math.sqrt(sum(c * c for c in v))
                if L == 0:
                    return self._result(False, "translate is zero", SwErrors.swInvalidParameter)
                params = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, v)
                return self._run_feature(doc, "Move face (translate)", lambda: fm.InsertMoveFace3(
                    1, False, 0.0, 0.0, params, _null_var(), 0, 0.0), extra={"translate": translate})
            return self._result(False, "action must be delete, offset, translate or replace", SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, "face_edit")
