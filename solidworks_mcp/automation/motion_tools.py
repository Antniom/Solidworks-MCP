"""
Motion studies (one tool, `motion_study`, with an `action`)
------------------------------------------------------------
create a study (animation / basic motion / motion analysis), set its duration, add rotary or linear
motors, rotate-model / explode animations, calculate, and export the animation as PNG frames.
SOLIDWORKS Visualize imports the motion study from the saved assembly. Requested in the 26 Nov
motion-study report.
"""

import logging
import math
import os
from typing import Any, Dict, List, Optional

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call, invoke_method

logger = logging.getLogger(__name__)

MOTION_ACTIONS = ("create", "list", "add_motor", "add_spring", "mate_keyframe", "rotate_model", "explode", "calculate",
                  "frames")
_STUDY_TYPE = {"animation": 1, "basic_motion": 2, "motion_analysis": 4}
_FM_LINEAR_MOTOR, _FM_ROTARY_MOTOR = 77, 78   # swFeatureNameID_e swFmAEMLinearMotor / swFmAEMRotationalMotor


class MotionToolOperations:
    """Mixin: motion_study."""

    def _motion_manager(self, doc):
        mgr = get_attr_or_call(doc.Extension, "GetMotionStudyManager")
        if mgr is None:
            raise RuntimeError("the motion study manager is not available (open an assembly)")
        return mgr

    def _motion_study_obj(self, doc, name: Optional[str]):
        mgr = self._motion_manager(doc)
        names = [str(n) for n in list(get_attr_or_call(mgr, "GetMotionStudyNames") or [])]
        if name:
            if name not in names:
                raise LookupError(f"no motion study '{name}'; studies: {names}")
            st = mgr.GetMotionStudy(name)
        else:
            st = None
            for n in names:
                s = mgr.GetMotionStudy(n)
                if bool(get_attr_or_call(s, "IsActive")):
                    st = s
            if st is None and names:
                st = mgr.GetMotionStudy(names[-1])
        if st is None:
            raise LookupError("no motion study: motion_study action 'create' first")
        get_attr_or_call(st, "Activate")
        return st

    def motion_study(self, action: str, name: Optional[str] = None, study_type: str = "animation",
                     duration: Optional[float] = None, motor: str = "rotary", location: Optional[Dict[str, Any]] = None,
                     direction: Optional[Dict[str, Any]] = None, relative_to: Optional[str] = None,
                     speed: Optional[float] = None, axis: str = "y", revolutions: int = 1,
                     frame_count: int = 24, filepath: Optional[str] = None, time: Optional[float] = None,
                     unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        if action not in MOTION_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(MOTION_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self.get_active_doc()
            if err:
                return err
            if self.get_document_type(doc) != "Assembly":
                return self._result(False, "motion studies need an assembly", SwErrors.swInvalidDocumentType)
            mgr = self._motion_manager(doc)
            if action == "list":
                names = [str(n) for n in list(get_attr_or_call(mgr, "GetMotionStudyNames") or [])]
                out = []
                for n in names:
                    s = mgr.GetMotionStudy(n)
                    out.append({"name": n, "type": int(get_attr_or_call(s, "StudyType") or 0),
                                "duration_s": float(get_attr_or_call(s, "GetDuration") or 0),
                                "features": int(get_attr_or_call(s, "GetMotionFeaturesCount") or 0),
                                "active": bool(get_attr_or_call(s, "IsActive"))})
                return self._result(True, f"{len(out)} motion stud{'y' if len(out) == 1 else 'ies'}", SwErrors.swSuccess,
                                    {"studies": out})
            if action == "create":
                st = get_attr_or_call(mgr, "CreateMotionStudy")
                if st is None:
                    return self._result(False, "could not create a motion study", SwErrors.swFeatureError)
                if name:
                    try:
                        st.Name = str(name)
                    except Exception:
                        pass
                get_attr_or_call(st, "Activate")
                t = _STUDY_TYPE.get(str(study_type).lower(), 1)
                try:
                    st.StudyType = t
                except Exception:
                    pass
                if duration:
                    st.SetDuration(float(duration))
                now_t = int(get_attr_or_call(st, "StudyType") or 0)
                note = "" if now_t == t else (f" (study type {study_type} is not available - the Motion add-in may be "
                                               "off - so it stays {now_t})")
                return self._result(True, f"Motion study '{get_attr_or_call(st, 'Name')}' created{note}", SwErrors.swSuccess,
                                    {"name": str(get_attr_or_call(st, "Name")), "type": now_t,
                                     "duration_s": float(get_attr_or_call(st, "GetDuration") or 0)})
            st = self._motion_study_obj(doc, name)
            sname = str(get_attr_or_call(st, "Name"))
            if duration and action != "create":
                st.SetDuration(float(duration))
            if action == "add_motor":
                if not location or speed is None:
                    return self._result(False, "add_motor needs location (a cylindrical face / circular edge for rotary, a "
                                               "face or edge for linear) and speed (rpm, or mm/s for linear)",
                                        SwErrors.swInvalidParameter)
                rotary = str(motor).lower() != "linear"
                md = st.CreateDefinition(_FM_ROTARY_MOTOR if rotary else _FM_LINEAR_MOTOR)
                if md is None:
                    return self._result(False, "could not create the motor definition", SwErrors.swFeatureError)
                loc = self._picked(doc, [location], unit)[0]
                from .assembly_tools import set_prop
                set_prop(md, "Location", loc)
                set_prop(md, "DirectionReference", self._picked(doc, [direction], unit)[0] if direction else loc)
                if relative_to:
                    rc = self._component(doc, relative_to)
                    if rc is None:
                        raise LookupError(f"component '{relative_to}' not found")
                    set_prop(md, "RelativeComponent", rc)
                v = float(speed) * (2.0 * math.pi / 60.0 if rotary else 0.001)  # rpm -> rad/s, mm/s -> m/s
                invoke_method(md, "ConstantSpeedMotor", v)
                f = st.CreateFeature(md)
                if f is None:
                    return self._result(False, "SolidWorks did not create the motor (the location must be on a component "
                                               "that can move)", SwErrors.swFeatureError)
                return self._result(True, f"{'Rotary' if rotary else 'Linear'} motor {speed} {'rpm' if rotary else 'mm/s'} "
                                          f"added to '{sname}': {get_attr_or_call(f, 'Name')}", SwErrors.swSuccess,
                                    {"study": sname, "motor": str(get_attr_or_call(f, "Name"))})
            if action == "add_spring":
                if not location or not direction or speed is None:
                    return self._result(False, "add_spring needs location and direction (the two faces/edges it joins) "
                                               "and speed = spring constant (N/mm)", SwErrors.swInvalidParameter)
                md = st.CreateDefinition(79)  # swFmAEMLinearSpring
                if md is None:
                    return self._result(False, "could not create the spring definition (basic motion or motion "
                                               "analysis study needed)", SwErrors.swFeatureError)
                from .assembly_tools import set_prop
                set_prop(md, "LoadReferences", self._picked(doc, [location, direction], unit))
                set_prop(md, "SpringConstant", float(speed) * 1000.0)  # N/mm -> N/m
                if time is not None:
                    set_prop(md, "FreeLength", self._units.to_meters(float(time), unit))
                f = st.CreateFeature(md)
                if f is None:
                    return self._result(False, "SolidWorks did not create the spring", SwErrors.swFeatureError)
                return self._result(True, f"Spring {speed} N/mm added to '{sname}': {get_attr_or_call(f, 'Name')}",
                                    SwErrors.swSuccess, {"study": sname, "spring": str(get_attr_or_call(f, "Name"))})
            if action == "mate_keyframe":
                # Animation keyframe: at `time`, drive the mate dimension to `speed` (mm or degrees); the
                # animation study records the change as a key (autokey).
                if not relative_to or time is None or speed is None:
                    return self._result(False, "mate_keyframe needs relative_to = mate name (distance/angle mate), time "
                                               "(s) and speed = the mate value at that time (mm or deg)",
                                        SwErrors.swInvalidParameter)
                st.SetTime(float(time))
                prm = doc.Parameter(f"D1@{relative_to}")
                if prm is None:
                    return self._result(False, f"no dimension D1@{relative_to} (a distance or angle mate)", SwErrors.swSelectionError)
                is_angle = "angle" in str(relative_to).lower()
                prm.SystemValue = math.radians(float(speed)) if is_angle else self._units.to_meters(float(speed), unit)
                get_attr_or_call(doc, "EditRebuild3")
                return self._result(True, f"Key at {time} s: {relative_to} = {speed} {'deg' if is_angle else 'mm'}",
                                    SwErrors.swSuccess, {"study": sname, "mate": relative_to, "time_s": time})
            if action in ("rotate_model", "explode"):
                dur = float(duration or 5.0)
                if action == "rotate_model":
                    ax = {"x": 0, "y": 1, "z": 2}.get(str(axis).lower(), 1)
                    ok = st.CreateByRotateModel(True, ax, int(revolutions or 1), 0, dur, 0.0)
                else:
                    ok = st.CreateByExplode(True, dur, 0.0)
                return self._result(bool(ok), f"{action.replace('_', ' ')} animation {'created' if ok else 'not created'} "
                                              f"in '{sname}' ({dur} s)" + ("" if ok or action != "explode" else
                                                                         ": the assembly needs an exploded view first "
                                                                         "(explode_assembly)"),
                                    SwErrors.swSuccess if ok else SwErrors.swFeatureError, {"study": sname})
            if action == "calculate":
                ok = get_attr_or_call(st, "Calculate")
                return self._result(bool(ok), f"'{sname}' {'calculated' if ok else 'did not calculate'} "
                                              f"({float(get_attr_or_call(st, 'GetDuration') or 0)} s)",
                                    SwErrors.swSuccess if ok else SwErrors.swFeatureError, {"study": sname})
            if action == "frames":
                # IMotionStudy.SaveToAVI returned False for every parameter set tried, so the animation is
                # exported as a PNG frame sequence (step the study time, capture the viewport). SOLIDWORKS
                # Visualize imports the motion study itself from the saved assembly.
                if not filepath:
                    return self._result(False, "frames needs filepath: a folder for the PNG frames", SwErrors.swInvalidParameter)
                n = max(2, int(frame_count or 24))
                dur = float(get_attr_or_call(st, "GetDuration") or 0)
                get_attr_or_call(st, "Calculate")
                files = []
                for i in range(n):
                    t_i = dur * i / (n - 1)
                    st.SetTime(t_i)
                    get_attr_or_call(doc, "GraphicsRedraw2")
                    fp = os.path.join(filepath, f"frame_{i:04d}.png")
                    r = self.capture_viewport(filepath=fp, view_name="current")
                    if not r.get("success"):
                        return self._result(False, f"frame {i} failed: {r.get('message')}", SwErrors.swExportError,
                                            {"frames": files})
                    files.append(fp)
                return self._result(True, f"{len(files)} frames of '{sname}' ({dur} s) saved to {filepath}",
                                    SwErrors.swSuccess, {"frames": files, "duration_s": dur})
        except LookupError as e:
            return self._result(False, str(e), SwErrors.swSelectionError)
        except Exception as e:
            logger.exception("motion_study")
            return self._result(False, f"motion_study {action} error: {e}", SwErrors.swGeneralError)
        return self._result(False, "unhandled", SwErrors.swInvalidParameter)
