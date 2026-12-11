"""
Assembly tools beyond add_component / add_mate
-----------------------------------------------
assembly_edit: linear and circular component patterns, mirror components, replace a component.
advanced_mate: symmetric, width, slot, screw, hinge, rack-pinion, linear coupler,
profile centre and lock mates (IAssemblyDoc.CreateMateData + CreateMate).
Requested in the 30 Nov "Assembly & Drawing" report.

Object-valued properties of the API data objects are set with DISPATCH_PROPERTYPUTREF: a plain
property put of a COM object is silently ignored by some of them under late binding.
"""

import logging
import math
import os
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call

logger = logging.getLogger(__name__)

# cam (9) is left out: CreateMate and AddMate5 for a cam mate threw inside SolidWorks and crashed it (Dec 2026).
# path (15): CreateMateData returns nothing for it; universal joint (19): no combination of entities built one.
_MATE = {"symmetric": 8, "width": 11, "rack_pinion": 13, "lock": 16, "screw": 17,
         "linear_coupler": 18, "slot": 21, "hinge": 22, "profile_center": 24}
_SW_FM_LOCAL_LPATTERN, _SW_FM_LOCAL_CIRPATTERN = 108, 109


def set_prop(obj: Any, name: str, value: Any, *index: Any) -> None:
    """Property put that also works for object / object-array values (PROPERTYPUTREF) and indexed props."""
    ole = obj._oleobj_
    dispid = ole.GetIDsOfNames(name)
    is_obj = hasattr(value, "_oleobj_") or (isinstance(value, (list, tuple)) and value and hasattr(value[0], "_oleobj_"))
    values = [value]
    if isinstance(value, (list, tuple)):
        items = list(value)
        # object arrays as SAFEARRAY(IDispatch) or SAFEARRAY(VARIANT): indexed properties (EntitiesToMate(type))
        # reject the first with a type mismatch
        values = [win32com.client.VARIANT(pythoncom.VT_ARRAY | (pythoncom.VT_DISPATCH if is_obj else pythoncom.VT_VARIANT), items)]
        if is_obj:
            values.append(win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_VARIANT, items))
    kinds = (pythoncom.DISPATCH_PROPERTYPUTREF, pythoncom.DISPATCH_PROPERTYPUT) if is_obj else (pythoncom.DISPATCH_PROPERTYPUT,)
    last = None
    for v in values:
        for k in kinds:
            try:
                ole.Invoke(dispid, 0, k, 0, *index, v)
                return
            except Exception as ex:
                last = ex
    raise last


class AssemblyToolOperations:
    """Mixin: assembly_edit and advanced_mate."""

    def _asm_doc(self):
        doc, err = self.get_active_doc()
        if err:
            return None, err
        if self.get_document_type(doc) != "Assembly":
            return None, self._result(False, "This tool needs an assembly document.", SwErrors.swInvalidDocumentType)
        return doc, None

    def _component(self, doc, name: str):
        """Exact path first; a bare name then means the top-level instance, and a leaf name inside a
        subassembly only when exactly one component has it (MCP-086: a top-level name used to resolve to a
        same-named part nested in a subassembly, so a delete removed the nested one)."""
        want = str(name).lower()
        comps = list(get_attr_or_call(doc, "GetComponents", False) or [])
        names = [str(get_attr_or_call(c, "Name2")) for c in comps]
        for c, n in zip(comps, names):
            if n.lower() == want:
                return c
        leaf = [c for c, n in zip(comps, names) if n.split("/")[-1].lower() == want]
        return leaf[0] if len(leaf) == 1 else None

    def _picked(self, doc, refs: List[Dict[str, Any]], unit: Optional[str]) -> List[Any]:
        """Select refs (faces/edges/planes...) and return the selected COM entities in order."""
        e = self._select_model_refs(list(refs), unit)
        if e:
            raise LookupError(e.get("message"))
        sm = doc.SelectionManager
        objs = [sm.GetSelectedObject6(i, -1) for i in range(1, int(sm.GetSelectedObjectCount2(-1)) + 1)]
        doc.ClearSelection2(True)
        if len(objs) != len(refs):
            raise LookupError(f"selected {len(objs)} of {len(refs)} references")
        return objs

    def _components_count(self, doc) -> int:
        try:
            return len(list(get_attr_or_call(doc, "GetComponents", True) or []))
        except Exception:
            return 0

    def _asm_feature(self, doc, what: str, build, extra: Optional[Dict] = None) -> Dict:
        n0 = self._components_count(doc)
        last0 = self._last_feature(doc)
        name0 = str(get_attr_or_call(last0, "Name")) if last0 is not None else None
        f = build()
        try:
            doc.ClearSelection2(True)
            get_attr_or_call(doc, "EditRebuild3")
        except Exception:
            pass
        if f is None or isinstance(f, bool):
            last = self._last_feature(doc)
            f = last if (last is not None and str(get_attr_or_call(last, "Name")) != name0) else None
        n1 = self._components_count(doc)
        if f is None:
            return self._result(False, f"SolidWorks did not create the {what}.", SwErrors.swFeatureError, extra or {})
        data = dict(extra or {})
        data.update({"feature_name": str(get_attr_or_call(f, "Name")), "components_before": n0, "components_after": n1})
        return self._result(True, f"{what} created: {data['feature_name']} (components {n0}->{n1})", SwErrors.swSuccess, data)

    # ---------------------------------------------------------------- patterns, mirror, replace
    def assembly_edit(self, action: str, components: Optional[List[str]] = None,
                      direction: Optional[Dict[str, Any]] = None, direction2: Optional[Dict[str, Any]] = None,
                      count: int = 2, spacing: Optional[float] = None, count2: int = 1, spacing2: Optional[float] = None,
                      axis: Optional[Dict[str, Any]] = None, angle: float = 360.0, equal_spacing: bool = True,
                      reverse: bool = False, plane: Optional[Dict[str, Any]] = None, new_path: Optional[str] = None,
                      all_instances: bool = False, shrinkage: Optional[float] = None, unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        try:
            doc, err = self._asm_doc()
            if err:
                return err
            comps = []
            for n in components or []:
                c = self._component(doc, n)
                if c is None:
                    return self._result(False, f"component '{n}' not found (list_components)", SwErrors.swSelectionError)
                comps.append(c)
            fm = doc.FeatureManager
            if action in ("linear_pattern", "circular_pattern"):
                if not comps:
                    return self._result(False, f"{action} needs components (seed component names)", SwErrors.swInvalidParameter)
                # Legacy FeatureLinearPattern5 / FeatureCircularPattern5 with marks: direction 1 = mark 2,
                # direction 2 = mark 4, seed components = mark 1 (probed). The data-definition route
                # (CreateDefinition 108/109) ignored D1Axis under late binding and built nothing.
                def sel(entity, mark, append):
                    sd = get_attr_or_call(doc.SelectionManager, "CreateSelectData")
                    sd.Mark = mark
                    return entity.Select4(append, sd) if not hasattr(entity, "Name2") else entity.Select4(append, sd, False)
                if action == "linear_pattern":
                    if not direction or not spacing:
                        return self._result(False, "linear_pattern needs direction (an edge, axis or face) and spacing",
                                            SwErrors.swInvalidParameter)
                    d1 = self._picked(doc, [direction], unit)[0]
                    d2 = self._picked(doc, [direction2], unit)[0] if direction2 else None
                    n2 = int(count2) if d2 is not None else 1

                    def build():
                        doc.ClearSelection2(True)
                        sel(d1, 2, False)
                        if d2 is not None:
                            sel(d2, 4, True)
                        for c in comps:
                            sel(c, 1, True)
                        return fm.FeatureLinearPattern5(
                            int(count), self._units.to_meters(float(spacing), unit), n2,
                            self._units.to_meters(float(spacing2 or spacing), unit), bool(reverse), False, "", "",
                            False, False, False, False, True, True, False, False, False, False, 0.0, 0.0, False, False)
                    return self._asm_feature(doc, "Linear component pattern", build,
                                             {"count": count, "spacing": spacing})
                if not axis:
                    return self._result(False, "circular_pattern needs axis (an axis, cylindrical face or circular edge)",
                                        SwErrors.swInvalidParameter)
                ax = self._picked(doc, [axis], unit)[0]
                total = math.radians(float(angle))

                def build():
                    doc.ClearSelection2(True)
                    sel(ax, 2, False)
                    for c in comps:
                        sel(c, 1, True)
                    return fm.FeatureCircularPattern5(int(count), total, bool(reverse), "", False, bool(equal_spacing),
                                                      False, False, False, False, 1, 0.0, "", False)
                return self._asm_feature(doc, "Circular component pattern", build, {"count": count, "angle": angle})
            if action == "mirror":
                if not comps or not plane:
                    return self._result(False, "mirror needs components and plane", SwErrors.swInvalidParameter)
                pl = self._picked(doc, [plane], unit)[0]

                def build():
                    fd = fm.CreateDefinition(116)  # swFmMirrorComponent
                    set_prop(fd, "MirrorPlane", pl)
                    set_prop(fd, "ComponentsToInstanceAlignToComponentOrigin", comps)
                    return fm.CreateFeature(fd)
                return self._asm_feature(doc, "Mirror components", build, {"components": components})
            if action == "replace":
                if len(comps) != 1 or not new_path:
                    return self._result(False, "replace needs one component and new_path", SwErrors.swInvalidParameter)
                from ..core import get_fs_policy
                ok, canon, msg = get_fs_policy().validate_path(new_path, must_exist=True)
                if not ok:
                    return self._result(False, f"Filesystem security violation: {msg}", SwErrors.swFileNotFoundError)
                old = str(get_attr_or_call(comps[0], "GetPathName"))
                doc.ClearSelection2(True)
                comps[0].Select4(False, win32com.client.VARIANT(pythoncom.VT_DISPATCH, None), False)
                ok = doc.ReplaceComponents2(canon, "", bool(all_instances), 0, True)
                get_attr_or_call(doc, "EditRebuild3")
                new = [str(get_attr_or_call(c, "Name2")) for c in list(get_attr_or_call(doc, "GetComponents", True) or [])
                       if os.path.normcase(str(get_attr_or_call(c, "GetPathName"))) == os.path.normcase(canon)]
                if not ok or not new:
                    return self._result(False, "Replace failed (the new file must be a part/assembly SolidWorks can open; "
                                               "mates that cannot re-attach are reported by inspect_rebuild_errors)",
                                        SwErrors.swFeatureError)
                return self._result(True, f"Replaced {components[0]} ({os.path.basename(old)}) with "
                                          f"{os.path.basename(canon)}: now {new}", SwErrors.swSuccess,
                                    {"old_path": old, "new_path": canon, "components": new})
            if action == "cavity":
                # IAssemblyDoc.InsertCavity4 in the target (mold block) edited in context; the tool components
                # (the design parts) are subtracted, scaled up by `shrinkage` %.
                if len(comps) < 2:
                    return self._result(False, "cavity needs components: the mold block first, then the part(s) to "
                                               "subtract", SwErrors.swInvalidParameter)
                target, tools = comps[0], comps[1:]
                if not str(get_attr_or_call(doc, "GetPathName") or ""):
                    return self._result(False, "cavity edits the block in context, which needs the assembly saved first "
                                               "(save_document)", SwErrors.swInvalidParameter)
                md = get_attr_or_call(target, "GetModelDoc2")

                def feats():
                    out, f = [], get_attr_or_call(md, "FirstFeature")
                    while f is not None:
                        out.append(str(get_attr_or_call(f, "Name")))
                        f = get_attr_or_call(f, "GetNextFeature")
                    return out

                def vol():
                    try:
                        return round(float(get_attr_or_call(md, "GetMassProperties")[3]) * 1e9, 3)
                    except Exception:
                        return None
                before, v0 = set(feats()), vol()
                doc.ClearSelection2(True)
                target.Select4(False, win32com.client.VARIANT(pythoncom.VT_DISPATCH, None), False)
                info = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
                if doc.EditPart2(True, False, info) != 0:
                    return self._result(False, f"could not edit {components[0]} in context (EditPart2 info {info.value})",
                                        SwErrors.swFeatureError)
                try:
                    doc.ClearSelection2(True)
                    for i, c in enumerate(tools):
                        c.Select4(i > 0, win32com.client.VARIANT(pythoncom.VT_DISPATCH, None), False)
                    s_pct = float(shrinkage or 0.0)
                    doc.InsertCavity4(s_pct, s_pct, s_pct, True, 1, -1)  # returns nothing; judged from the tree below
                finally:
                    get_attr_or_call(doc, "EditAssembly")
                    get_attr_or_call(doc, "EditRebuild3")
                new = [n for n in feats() if n not in before]
                if not new:
                    return self._result(False, "Cavity was not created (the parts must overlap the block).",
                                        SwErrors.swFeatureError)
                v1 = vol()
                return self._result(True, f"Cavity {new[-1]} in {components[0]} from {components[1:]} (shrinkage "
                                          f"{shrinkage or 0} %), block volume {v0} -> {v1} mm3", SwErrors.swSuccess,
                                    {"feature_name": new[-1], "volume_before_mm3": v0, "volume_after_mm3": v1})
            return self._result(False, "action must be linear_pattern, circular_pattern, mirror, replace or cavity",
                                SwErrors.swInvalidParameter)
        except LookupError as e:
            return self._result(False, str(e), SwErrors.swSelectionError)
        except Exception as e:
            logger.exception("assembly_edit")
            return self._result(False, f"assembly_edit {action} error: {e}", SwErrors.swFeatureError)

    # ---------------------------------------------------------------- advanced mates
    def advanced_mate(self, type: str, entities: Optional[List[Dict[str, Any]]] = None,
                      plane: Optional[Dict[str, Any]] = None, width: Optional[List[Dict[str, Any]]] = None,
                      tab: Optional[List[Dict[str, Any]]] = None, ratio: Optional[List[float]] = None,
                      pitch: Optional[float] = None, diameter: Optional[float] = None,
                      components: Optional[List[str]] = None, reverse: bool = False, unit: Optional[str] = None) -> Dict:
        t = str(type or "").lower()
        if t not in _MATE:
            return self._result(False, f"type must be one of {sorted(_MATE)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self._asm_doc()
            if err:
                return err
            m = lambda v: self._units.to_meters(float(v), unit)  # noqa: E731
            md = doc.CreateMateData(_MATE[t])
            if md is None:
                return self._result(False, f"CreateMateData({t}) returned nothing", SwErrors.swFeatureError)
            ents = self._picked(doc, entities, unit) if entities and t != "rack_pinion" else []
            if t == "symmetric":
                if len(ents) != 2 or not plane:
                    raise ValueError("symmetric needs two entities and plane")
                set_prop(md, "SymmetryPlane", self._picked(doc, [plane], unit)[0])
                set_prop(md, "EntitiesToMate", ents)
            elif t == "width":
                if not width or not tab:
                    raise ValueError("width needs width (two faces of the slot) and tab (two faces or a cylinder face)")
                set_prop(md, "WidthSelection", self._picked(doc, width, unit))
                set_prop(md, "TabSelection", self._picked(doc, tab, unit))
                set_prop(md, "ConstraintType", 0)  # centred
            elif t in ("slot", "lock", "profile_center"):
                need = 0 if t == "lock" else 2
                if len(ents) < need:
                    raise ValueError(f"{t} needs {'two components' if t == 'lock' else 'two entities'}")
                if t == "lock":
                    comps = [self._component(doc, n) for n in (components or [])]
                    if len(comps) != 2 or any(c is None for c in comps):
                        raise ValueError("lock needs components: two component names")
                    set_prop(md, "EntitiesToMate", comps)
                else:
                    set_prop(md, "EntitiesToMate", ents)
            elif t == "screw":
                if len(ents) != 2 or not pitch:
                    raise ValueError("screw needs two cylindrical faces/axes and pitch (distance per revolution)")
                set_prop(md, "EntitiesToMate", ents)
                set_prop(md, "RevolutionType", 1)  # distance per revolution
                set_prop(md, "RevolutionVal", m(pitch))
                set_prop(md, "Reverse", bool(reverse))
            elif t == "hinge":
                # indexed EntitiesToMate(EntityType): 0 = concentric pair, 1 = coincident pair
                if len(ents) != 4:
                    raise ValueError("hinge needs four entities: two cylinders (concentric) then two faces (coincident)")
                set_prop(md, "EntitiesToMate", ents[0:2], 0)
                set_prop(md, "EntitiesToMate", ents[2:4], 1)
            elif t == "rack_pinion":
                # Indexed EntitiesToMate puts fail with a type mismatch under late binding; the API help allows
                # pre-selection instead: cam face mark 1 + follower mark 8; rack mark 64 + pinion mark 128.
                if not entities or len(entities) != 2:
                    raise ValueError("rack_pinion needs two entities: a linear edge of the rack, then a circular edge "
                                     "or cylinder of the pinion")
                if t == "rack_pinion" and diameter:
                    set_prop(md, "DiameterType", 0)
                    set_prop(md, "DiameterVal", m(diameter))
                marks = [64, 128]
                e = self._select_model_refs(list(entities), unit, marks=marks)
                if e:
                    raise LookupError(e.get("message"))
            elif t == "linear_coupler":
                if len(ents) != 2 or not ratio:
                    raise ValueError("linear_coupler needs two entities (one per moving component) and ratio [num, den]")
                set_prop(md, "MateEntity1", ents[0])
                set_prop(md, "MateEntity2", ents[1])
                set_prop(md, "CouplerRatioNumerator", m(ratio[0]))
                set_prop(md, "CouplerRatioDenominator", m(ratio[1]))
                set_prop(md, "Reverse", bool(reverse))
            else:
                if len(ents) < 2:
                    raise ValueError(f"{t} needs entities")
                set_prop(md, "EntitiesToMate", ents)
            pre = None
            try:
                from ..core.post_conditions import capture_pre_mutation_state
                pre = capture_pre_mutation_state(doc)
            except Exception:
                pass
            mate = doc.CreateMate(md)
            get_attr_or_call(doc, "EditRebuild3")
            if mate is None:
                return self._result(False, f"SolidWorks did not create the {t} mate (check the entity types and that "
                                           "the components can move to satisfy it).", SwErrors.swFeatureError)
            name = str(get_attr_or_call(mate, "Name"))
            err_code = None
            try:
                err_code = int(get_attr_or_call(get_attr_or_call(mate, "GetSpecificFeature2"), "GetMateError2") or 0)
            except Exception:
                pass
            return self._result(True, f"{t} mate created: {name}", SwErrors.swSuccess,
                                {"mate": name, "type": t, "mate_error": err_code})
        except (ValueError, LookupError) as e:
            return self._result(False, str(e), SwErrors.swInvalidParameter if isinstance(e, ValueError)
                                else SwErrors.swSelectionError)
        except Exception as e:
            logger.exception("advanced_mate")
            return self._result(False, f"advanced_mate {t} error: {e}", SwErrors.swFeatureError)
