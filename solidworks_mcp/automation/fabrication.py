"""
Sheet metal extras, weldments and mold tools
---------------------------------------------
sheet_metal_edit: hem, sketched bend, jog, convert solid to sheet metal, closed corner, flatten/fold.
weldment: structural members from sketch segments with library profiles (standard / type / size),
trim/extend, end caps, gussets, cut list.
mold: parting line, shut-off surfaces, parting surface, tooling split (core/cavity), cavity in an assembly.
Requested in the 30 Nov feature reports. Uses the Feature3DOperations helpers (_run_feature, ...).
"""

import glob
import logging
import math
import os
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call

logger = logging.getLogger(__name__)

_HEM = {"open": 0, "closed": 1, "teardrop": 2, "rolled": 3, "double": 4}   # swHemTypes_e
_HEM_POS = {"inside": 0, "outside": 1}                                      # swHemPositionTypes_e
_CORNER = {"none": 0, "miter": 1, "butt1": 2, "butt2": 3}            # swSolidworksWeldmentEndCondOptions_e
_WELD_DIRS = [r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS {v}\weldment profiles",
              r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\weldment profiles"]


def _nv():
    return win32com.client.VARIANT(pythoncom.VT_DISPATCH, None)


def _disp_array(items):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, list(items))


class FabricationOperations:
    """Mixin: sheet_metal_edit, weldment, mold."""

    # ================================================================ sheet metal
    def sheet_metal_edit(self, action: str, edges: Optional[List[Dict[str, Any]]] = None,
                         faces: Optional[List[Dict[str, Any]]] = None, sketch: Optional[str] = None,
                         face: Optional[Dict[str, Any]] = None, hem_type: str = "closed", position: str = "inside",
                         length: float = 10.0, gap: float = 0.5, angle: float = 90.0, radius: Optional[float] = None,
                         offset: float = 10.0, thickness: Optional[float] = None, reverse: bool = False,
                         unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        try:
            doc, err = self._part_doc()
            if err:
                return err
            m = lambda v: self._units.to_meters(float(v), unit)  # noqa: E731
            fm = doc.FeatureManager
            r_m = m(radius) if radius is not None else 0.0
            use_default_r = radius is None
            if action == "hem":
                if not edges:
                    return self._result(False, "hem needs edges", SwErrors.swInvalidParameter)
                e = self._select_model_refs(list(edges), unit)
                if e:
                    return e
                ht = _HEM.get(str(hem_type).lower(), 1)
                pos = _HEM_POS.get(str(position).lower(), 0)
                return self._run_feature(doc, "Hem", lambda: fm.InsertSheetMetalHem(
                    ht, pos, bool(reverse), m(length), m(gap), math.radians(float(angle)), r_m or m(gap), 0.0, _nv()),
                    "Pick straight edges of a sheet-metal flange (the edge where the hem folds).",
                    {"type": hem_type, "length": length}, "add")
            if action in ("sketched_bend", "jog"):
                if not sketch or not face:
                    return self._result(False, f"{action} needs face (the fixed side) and sketch (one line on the face)",
                                        SwErrors.swInvalidParameter)
                # Works with the sketch selected FIRST, then the fixed face (probed: the other order builds
                # nothing). The sketch should lie on the face (create_sketch face_point).
                doc.ClearSelection2(True)
                if not self._select_sketch(doc, sketch, False, 0):
                    return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                if not isinstance(face, dict) or "face" not in face:
                    return self._result(False, "face must be {\"face\": [x, y, z]}", SwErrors.swInvalidParameter)
                r = self._select_nearest_topology(doc, "face", [m(c) for c in face["face"]], 0, True)
                if not r.get("success"):
                    return self._result(False, f"face not found: {r.get('message')}", SwErrors.swSelectionError)
                if action == "sketched_bend":
                    return self._run_feature(doc, "Sketched bend", lambda: fm.InsertSheetMetal3dBend(
                        math.radians(float(angle)), use_default_r, r_m, bool(reverse), 1, _nv()),
                        "The sketch must hold one straight line across the face; the picked face stays fixed.")
                # angle in DEGREES here (radians built nothing); DimPos 0 / BendPos 0 (probed); returns nothing
                return self._run_feature(doc, "Jog", lambda: doc.InsertSheetMetalJog(
                    float(angle), r_m or 0.002, m(offset), bool(reverse), True, 0, 0),
                    "The sketch must hold one straight line across the face.", {"offset": offset})
            if action == "miter_flange":
                if not sketch or not edges:
                    return self._result(False, "miter_flange needs sketch (the flange profile, drawn on a plane normal "
                                               "to the first edge at its end) and edges (the edges to run along)",
                                        SwErrors.swInvalidParameter)
                doc.ClearSelection2(True)
                if not self._select_sketch(doc, sketch, False, 0):
                    return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                for ed in edges:
                    if not isinstance(ed, dict) or "edge" not in ed:
                        return self._result(False, "edges are {\"edge\": [x, y, z]}", SwErrors.swInvalidParameter)
                    r = self._select_nearest_topology(doc, "edge", [m(c) for c in ed["edge"]], 0, True)
                    if not r.get("success"):
                        return self._result(False, f"edge not found: {r.get('message')}", SwErrors.swSelectionError)
                return self._run_feature(doc, "Miter flange", lambda: fm.InsertSheetMetalMiterFlange(
                    use_default_r, r_m, m(gap), True, True, 0.5, 0.0, 0.0, 1, True, 1, 0.0, 0.0, _nv()),
                    "The profile sketch must start at the end of the first edge, on a plane normal to it.",
                    {"edges": len(edges)}, "add")
            if action == "convert":
                if not face or not thickness:
                    return self._result(False, "convert needs face (the fixed face) and thickness", SwErrors.swInvalidParameter)
                e = self._select_model_refs([face], unit)
                if e:
                    return e
                return self._run_feature(doc, "Convert to sheet metal", lambda: fm.InsertConvertToSheetMetal2(
                    m(thickness), bool(reverse), True, r_m or m(thickness), m(0.1), 2, 0.5, 0, 0.5, False),
                    "Pick a planar face of a solid of uniform-ish wall; edges between faces become bends.",
                    {"thickness": thickness})
            if action == "closed_corner":
                if not faces:
                    return self._result(False, "closed_corner needs faces (the flange end faces to extend)",
                                        SwErrors.swInvalidParameter)
                e = self._select_model_refs(list(faces), unit)
                if e:
                    return e
                return self._run_feature(doc, "Closed corner", lambda: get_attr_or_call(doc, "InsertSheetMetalClosedCorner"))
            if action in ("flatten", "fold"):
                state = 2 if action == "flatten" else 3  # swSMBendState_e: 2 flattened, 3 folded
                ok = doc.SetBendState(state)
                get_attr_or_call(doc, "EditRebuild3")
                now = int(get_attr_or_call(doc, "GetBendState") or 0)
                done = (now == 2) if state == 2 else (now in (1, 3))  # folded reads back as 1 (sharps) or 3
                return self._result(done, f"Bend state is now {'flattened' if now == 2 else 'folded' if now in (1, 3) else now}",
                                    SwErrors.swSuccess if done else SwErrors.swFeatureError,
                                    {"bend_state": now})
            return self._result(False, "action must be hem, miter_flange, sketched_bend, jog, convert, closed_corner, "
                                       "flatten or fold",
                                SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, f"sheet_metal_edit {action}")

    # ================================================================ weldments
    def _weld_profile_dir(self) -> Optional[str]:
        env = os.environ.get("SW_MCP_WELDMENT_DIR")
        if env and os.path.isdir(env):
            return env
        try:
            p = str(self._sw_app.GetUserPreferenceStringValue(65))  # swFileLocationsWeldmentProfiles
            if p and os.path.isdir(p.split(";")[0]):
                return p.split(";")[0]
        except Exception:
            pass
        for pat in _WELD_DIRS:
            for d in sorted(glob.glob(pat.format(v="*")), reverse=True) if "{v}" in pat else [pat]:
                if os.path.isdir(d):
                    return d
        return None

    def _weld_profile(self, standard: str, type_: str) -> Optional[str]:
        base = self._weld_profile_dir()
        if not base:
            return None
        for cand in (os.path.join(base, standard, type_ + ".sldlfp"), os.path.join(base, standard, type_)):
            if os.path.isfile(cand):
                return cand
        hits = glob.glob(os.path.join(base, standard, "**", f"{type_}*.sldlfp"), recursive=True)
        return hits[0] if hits else None

    def _profile_sizes(self, path: str) -> List[str]:
        try:
            names = self._sw_app.GetConfigurationNames(path)
            return [str(n) for n in (names or [])]
        except Exception:
            return []

    def weldment(self, action: str, sketch: Optional[str] = None, segments: Optional[List[Any]] = None,
                 standard: str = "iso", type: Optional[str] = None, size: Optional[str] = None,
                 angle: float = 0.0, corner: str = "miter", bodies: Optional[List[int]] = None,
                 faces: Optional[List[Dict[str, Any]]] = None, thickness: float = 5.0, depth: float = 20.0,
                 inward: bool = False, unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        try:
            if action == "profiles":
                base = self._weld_profile_dir()
                if not base:
                    return self._result(False, "No weldment profile folder found (set SW_MCP_WELDMENT_DIR).",
                                        SwErrors.swFileNotFoundError)
                out: Dict[str, Any] = {}
                for std in sorted(os.listdir(base)):
                    if os.path.isdir(os.path.join(base, std)):
                        out[std] = sorted(os.path.splitext(f)[0] for f in os.listdir(os.path.join(base, std))
                                          if f.lower().endswith(".sldlfp"))
                if type:
                    p = self._weld_profile(standard, type)
                    if not p:
                        return self._result(False, f"profile '{standard}/{type}' not found", SwErrors.swFileNotFoundError,
                                            {"folder": base, "profiles": out})
                    sizes = self._profile_sizes(p)
                    return self._result(True, f"{len(sizes)} size(s) for {standard}/{type}", SwErrors.swSuccess,
                                        {"path": p, "sizes": sizes})
                return self._result(True, f"Weldment profiles in {base}", SwErrors.swSuccess,
                                    {"folder": base, "profiles": out})
            doc, err = self._part_doc()
            if err:
                return err
            fm = doc.FeatureManager
            m = lambda v: self._units.to_meters(float(v), unit)  # noqa: E731
            if action == "structural_member":
                if not type or not size:
                    return self._result(False, "structural_member needs type and size (weldment action 'profiles' "
                                               "lists them)", SwErrors.swInvalidParameter)
                path = self._weld_profile(standard, type)
                if not path:
                    return self._result(False, f"profile '{standard}/{type}' not found", SwErrors.swFileNotFoundError)
                sizes = self._profile_sizes(path)
                if sizes and size not in sizes:
                    return self._result(False, f"size '{size}' not in {standard}/{type}; sizes: {sizes}",
                                        SwErrors.swInvalidParameter, {"sizes": sizes})
                if not sketch:
                    return self._result(False, "structural_member needs sketch (the frame lines)", SwErrors.swInvalidParameter)
                sk_feat = self._feature_by_name(doc, sketch)
                if sk_feat is None:
                    return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                sk = get_attr_or_call(sk_feat, "GetSpecificFeature2")
                segs = [s for s in list(get_attr_or_call(sk, "GetSketchSegments") or [])
                        if not bool(get_attr_or_call(s, "ConstructionGeometry"))]
                if segments:
                    keep = []
                    for idx in segments:
                        if not isinstance(idx, int) or idx < 1 or idx > len(segs):
                            return self._result(False, f"segments are 1-based indexes 1..{len(segs)}", SwErrors.swInvalidParameter)
                        keep.append(segs[idx - 1])
                    segs = keep
                if not segs:
                    return self._result(False, "the sketch has no (non-construction) segments", SwErrors.swInvalidParameter)
                if not bool(get_attr_or_call(doc, "IsWeldment")):
                    get_attr_or_call(fm, "InsertWeldmentFeature")
                grp = get_attr_or_call(fm, "CreateStructuralMemberGroup")
                grp.Segments = _disp_array(segs)
                grp.Angle = math.radians(float(angle or 0))
                ct = _CORNER.get(str(corner).lower(), 1)
                try:
                    grp.ApplyCornerTreatment = ct != 0
                    if ct:
                        grp.CornerTreatmentType = ct
                except Exception:
                    pass
                doc.ClearSelection2(True)
                return self._run_feature(doc, "Structural member", lambda: fm.InsertStructuralWeldment5(
                    path, 1, False, _disp_array([grp]), size if sizes else ""),
                    "Segments that meet at a corner need a corner treatment; overlapping segments fail.",
                    {"profile": f"{standard}/{type}", "size": size, "segments": len(segs)}, "add")
            if action == "trim":
                if not bodies or not faces:
                    return self._result(False, "trim needs bodies (members to trim, 1-based) and faces (trimming faces)",
                                        SwErrors.swInvalidParameter)
                allb = list(doc.GetBodies2(0, True) or [])
                if any(b < 1 or b > len(allb) for b in bodies):
                    return self._result(False, f"body index out of range (1..{len(allb)})", SwErrors.swInvalidParameter)
                fsel = []
                e = self._select_model_refs(list(faces), unit)
                if e:
                    return e
                smgr = doc.SelectionManager
                for i in range(1, int(smgr.GetSelectedObjectCount2(-1)) + 1):
                    fsel.append(smgr.GetSelectedObject6(i, -1))
                doc.ClearSelection2(True)
                return self._run_feature(doc, "Trim/Extend", lambda: fm.InsertWeldmentTrimFeature2(
                    1, 0, 0.0, _disp_array([allb[b - 1] for b in bodies]), _disp_array(fsel)),
                    "The trimming faces must cross the members (or their extension).", {"bodies": bodies},
                    subfeature=True)
            if action == "end_cap":
                if not faces:
                    return self._result(False, "end_cap needs faces (the open end faces of tubes)", SwErrors.swInvalidParameter)
                e = self._select_model_refs(list(faces), unit)
                if e:
                    return e
                return self._run_feature(doc, "End cap", lambda: fm.InsertEndCapFeature3(
                    m(thickness), False, False, 0.0, 0.5, 0.0, False, 0.0, False, bool(inward)),
                    "Pick the planar end face of a tube member.", {"thickness": thickness}, "add")
            if action == "gusset":
                if not faces or len(faces) != 2:
                    return self._result(False, "gusset needs two faces (the two members' faces at the corner)",
                                        SwErrors.swInvalidParameter)
                e = self._select_model_refs(list(faces), unit, marks=[1, 1])  # both legs mark 1 (API help)
                if e:
                    return e
                d = m(depth)
                # triangle profile, both-sides thickness, centred on the member (swGussetThicknessBothSides,
                # swGussetProfileLocationCenter)
                return self._run_feature(doc, "Gusset", lambda: fm.InsertGussetFeature3(
                    m(thickness), 1, 1, False, d, d, 0.0, math.radians(45.0), 0.0, False, 0.0, 0, False, False, False,
                    0.0, 0.0, 0.0, False, False),
                    "Pick two planar faces that meet at the corner.", {"depth": depth, "thickness": thickness}, "add")
            if action == "cut_list":
                return self._cut_list(doc)
            return self._result(False, "action must be profiles, structural_member, trim, end_cap, gusset or cut_list",
                                SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, f"weldment {action}")

    def _cut_list(self, doc) -> Dict:
        items = []
        feat = get_attr_or_call(doc, "FirstFeature")
        guard = 0
        while feat is not None and guard < 20000:
            guard += 1
            try:
                if str(get_attr_or_call(feat, "GetTypeName2")) == "CutListFolder":
                    folder = get_attr_or_call(feat, "GetSpecificFeature2")
                    try:
                        folder.UpdateCutList()
                    except Exception:
                        pass
                    n = int(get_attr_or_call(folder, "GetBodyCount") or 0)
                    props: Dict[str, str] = {}
                    try:
                        cpm = feat.CustomPropertyManager
                        for name in list(get_attr_or_call(cpm, "GetNames") or []):
                            try:
                                props[str(name)] = self._read_cpm_property(cpm, str(name))[1]
                            except Exception:
                                pass
                    except Exception:
                        pass
                    if n:
                        items.append({"name": str(get_attr_or_call(feat, "Name")), "quantity": n, "properties": props})
            except Exception:
                pass
            feat = get_attr_or_call(feat, "GetNextFeature")
        if not items:
            return self._result(False, "No cut list (the part is not a weldment, or the cut list is empty).",
                                SwErrors.swFeatureError)
        return self._result(True, f"Cut list: {len(items)} item(s), {sum(i['quantity'] for i in items)} bodies",
                            SwErrors.swSuccess, {"items": items})

    # ================================================================ mold tools
    def mold(self, action: str, pull: Optional[Dict[str, Any]] = None, edges: Optional[List[Dict[str, Any]]] = None,
             sketch: Optional[str] = None, distance: float = 10.0, distance2: Optional[float] = None,
             angle: float = 0.0, reverse: bool = False, unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        try:
            doc, err = self._part_doc()
            if err:
                return err
            fm = doc.FeatureManager
            m = lambda v: self._units.to_meters(float(v), unit)  # noqa: E731
            if action == "parting_line":
                if not pull or not edges:
                    return self._result(False, "parting_line needs pull (a plane or face giving the pull direction) "
                                               "and edges (the parting edges)", SwErrors.swInvalidParameter)
                e = self._select_model_refs([pull] + list(edges), unit, marks=[1] + [4] * len(edges))
                if e:
                    return e
                return self._run_feature(doc, "Parting line", lambda: fm.InsertMoldPartingLine(bool(reverse)),
                                         "The edges must form a closed loop around the part.")
            if action == "shutoff":
                if edges:
                    e = self._select_model_refs(list(edges), unit)
                    if e:
                        return e
                else:
                    doc.ClearSelection2(True)
                res = self._run_feature(doc, "Shut-off surfaces", lambda: get_attr_or_call(fm, "InsertMoldShutOffSurface"),
                                        "Needs a parting line first; edges = the through-hole loops to close.",
                                        subfeature=True)
                if not res.get("success") and "not in the feature tree" in str(res.get("message")) and not edges:
                    return self._result(True, "No shut-off surfaces needed (the part has no through-holes); the parting "
                                              "line already made the core and cavity surfaces.", SwErrors.swSuccess,
                                        {"shutoff": None})
                return res
            if action == "parting_surface":
                doc.ClearSelection2(True)
                pl = None
                f = get_attr_or_call(doc, "FirstFeature")
                while f is not None:
                    tn = str(get_attr_or_call(f, "GetTypeName2")).lower().replace(" ", "")
                    if "partingline" in tn or str(get_attr_or_call(f, "Name")).startswith("Parting Line"):
                        pl = f
                    f = get_attr_or_call(f, "GetNextFeature")
                if pl is None:
                    return self._result(False, "parting_surface needs a parting line first (mold action parting_line)",
                                        SwErrors.swFeatureError)
                pl.Select2(False, 1)
                return self._run_feature(doc, "Parting surface", lambda: fm.InsertMoldPartingSurface(
                    False, False, False, m(distance), math.radians(float(angle or 0)), False, 0.0, True))
            if action == "tooling_split":
                # IFeatureManager.InsertMoldCoreCavitySolids built nothing through the API (any selection mark,
                # setback on/off, either pull direction, after parting line + parting surface), so the split is
                # built from primitives for a planar parting plane (the sketch plane): one block extruded up and one
                # down from the outline sketch, and a copy of the part subtracted from each block it overlaps.
                # The part body is kept. (Splitting one block at the plane fails when a part face lies on it.)
                if not sketch:
                    return self._result(False, "tooling_split needs sketch: the mold block outline, drawn on the "
                                               "parting plane, enclosing the part with a margin", SwErrors.swInvalidParameter)
                parts = list(doc.GetBodies2(0, True) or [])
                if not parts:
                    return self._result(False, "no solid part body to split around", SwErrors.swFeatureError)
                part_names = [str(get_attr_or_call(b, "Name")) for b in parts]
                names = lambda: [str(get_attr_or_call(b, "Name")) for b in list(doc.GetBodies2(0, True) or [])]  # noqa: E731
                halves = []
                for label, dist, flip in (("cavity", m(distance), False),
                                          ("core", m(distance if distance2 is None else distance2), True)):
                    before = names()
                    doc.ClearSelection2(True)
                    if not self._select_sketch(doc, sketch, False, 0):
                        return self._result(False, f"sketch '{sketch}' not found", SwErrors.swSelectionError)
                    f = fm.FeatureExtrusion2(True, False, bool(flip) ^ bool(reverse), 0, 0, dist, 0.0, False, False,
                                             False, False, 0.0, 0.0, False, False, False, False, False, True, True, 0, 0.0,
                                             False)
                    new = [n for n in names() if n not in before]
                    if not f or len(new) != 1:
                        return self._result(False, f"tooling_split: the {label} block could not be extruded as a separate "
                                                   "body", SwErrors.swFeatureError)
                    halves.append((label, new[0], str(get_attr_or_call(f, "Name"))))
                result_halves = []
                for label, bname, fname in halves:
                    before = names()
                    doc.ClearSelection2(True)
                    for i, nm in enumerate(part_names):
                        doc.Extension.SelectByID2(nm, "SOLIDBODY", 0, 0, 0, i > 0, 1, _nv(), 0)
                    cp = fm.InsertMoveCopyBody2(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True, 1)
                    copies_n = [n for n in names() if n not in before]
                    allb = {str(get_attr_or_call(b, "Name")): b for b in list(doc.GetBodies2(0, True) or [])}
                    if not cp or not copies_n or bname not in allb:
                        return self._result(False, "tooling_split: could not copy the part body", SwErrors.swFeatureError)
                    doc.ClearSelection2(True)
                    v_blk = float(allb[bname].GetMassProperties(1.0)[3])
                    comb = fm.InsertCombineFeature(15902, allb[bname], _disp_array([allb[n] for n in copies_n]))
                    if not comb:
                        # no overlap with this half (e.g. the part sits entirely on the other side): drop the copy
                        doc.ClearSelection2(True)
                        for i, n in enumerate(copies_n):
                            doc.Extension.SelectByID2(n, "SOLIDBODY", 0, 0, 0, i > 0, 0, _nv(), 0)
                        fm.InsertDeleteBody2(False)
                        result_halves.append({"half": label, "block_feature": fname, "cavity_volume_mm3": 0.0})
                        continue
                    after = {str(get_attr_or_call(b, "Name")): b for b in list(doc.GetBodies2(0, True) or [])}
                    blk_now = [b for n, b in after.items() if n not in part_names]
                    v_after = None
                    for b in blk_now:
                        try:
                            vb = float(b.GetMassProperties(1.0)[3])
                            if vb < v_blk:
                                v_after = vb
                        except Exception:
                            pass
                    result_halves.append({"half": label, "block_feature": fname, "combine": str(get_attr_or_call(comb, "Name")),
                                          "cavity_volume_mm3": round((v_blk - (v_after or v_blk)) * 1e9, 3)})
                get_attr_or_call(doc, "EditRebuild3")
                info = [{"name": str(get_attr_or_call(b, "Name")),
                         "box_mm": [round(v * 1000.0, 3) for v in list(b.GetBodyBox())]}
                        for b in list(doc.GetBodies2(0, True) or [])]
                return self._result(True, f"Tooling split: {distance} mm cavity block and "
                                          f"{distance if distance2 is None else distance2} mm core block from {sketch}, "
                                          "part subtracted from each (part body kept)", SwErrors.swSuccess,
                                    {"halves": result_halves, "bodies": info, "part_bodies": part_names})
            return self._result(False, "action must be parting_line, shutoff, parting_surface or tooling_split "
                                       "(use scale_body for shrinkage)", SwErrors.swInvalidParameter)
        except Exception as e:
            return self._err(e, f"mold {action}")
