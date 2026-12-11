"""
FEA setup and results beyond pressure/force/fixtures (one tool, `fea_setup`)
-----------------------------------------------------------------------------
gravity, torque, centrifugal, global contact, contact sets between faces, and the results of frequency
(natural frequencies) and buckling (load factors) studies. Requested in the 30 Nov FEA report.
"""

import logging
import math
from typing import Any, Dict, List, Optional

import pythoncom
import win32com.client

from ..constants import SwErrors
from ..core.com_compat import byref_int, com_out, get_attr_or_call

logger = logging.getLogger(__name__)

FEA_ACTIONS = ("gravity", "torque", "centrifugal", "global_contact", "contact_set", "frequencies", "buckling_factors")
_CONTACT = {"bonded": 0, "free": 1, "no_penetration": 2}
_CONTACT_SET = {"no_penetration": 0, "bonded": 1, "shrink_fit": 2, "free": 3}


class FeaExtraOperations:
    """Mixin: fea_setup."""

    def _selected_objs(self, doc, refs, unit) -> List[Any]:
        e = self._select_model_refs(list(refs), unit)
        if e:
            raise LookupError(e.get("message"))
        sm = doc.SelectionManager
        objs = [sm.GetSelectedObject6(i, -1) for i in range(1, int(sm.GetSelectedObjectCount2(-1)) + 1)]
        doc.ClearSelection2(True)
        return objs

    def fea_setup(self, action: str, direction: Optional[List[float]] = None, value: Optional[float] = None,
                  faces: Optional[List[Dict[str, Any]]] = None, axis: Optional[Dict[str, Any]] = None,
                  targets: Optional[List[Dict[str, Any]]] = None, contact_type: str = "bonded",
                  rpm: Optional[float] = None, study_name: Optional[str] = None, unit: Optional[str] = None) -> Dict:
        action = str(action or "").lower()
        if action not in FEA_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(FEA_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            doc, err = self._validate_doc_for_simulation()
            if err:
                return err
            ok, msg, study = self._get_active_study(study_name)
            if not ok or not study:
                return self._result(False, msg, SwErrors.swSimulationError)
            sname = str(get_attr_or_call(study, "Name"))
            if action in ("frequencies", "buckling_factors"):
                res = get_attr_or_call(study, "Results")
                if res is None:
                    return self._result(False, f"study '{sname}' has no results: run mesh_and_run_simulation first",
                                        SwErrors.swSimulationError)
                e = byref_int(0)
                raw = res.GetResonantFrequencies(e) if action == "frequencies" else res.GetBucklingLoadFactors(e)
                # The array itself comes back (a tuple of numbers); with early binding it is (array, error).
                if isinstance(raw, tuple) and raw and isinstance(raw[0], (tuple, list)):
                    raw = raw[0]
                vals = [float(v) for v in list(raw or [])]
                if not vals:
                    return self._result(False, f"no {action.replace('_', ' ')} (error {getattr(e, 'value', '?')}); is "
                                               f"'{sname}' a {'frequency' if action == 'frequencies' else 'buckling'} "
                                               "study that has been run?", SwErrors.swSimulationError)
                if action == "frequencies":
                    # groups of 4: mode number, rad/s, Hz, period (s)
                    modes = [{"mode": int(vals[i]), "rad_s": round(vals[i + 1], 4), "hz": round(vals[i + 2], 4),
                              "period_s": vals[i + 3]} for i in range(0, len(vals) - 3, 4)]
                    return self._result(True, f"{len(modes)} natural frequencies (Hz): "
                                              + ", ".join(f"{mm['hz']:.4g}" for mm in modes),
                                        SwErrors.swSuccess, {"study": sname, "modes": modes,
                                                             "frequencies_hz": [mm["hz"] for mm in modes]})
                # groups of 2: mode number, load factor
                modes = [{"mode": int(vals[i]), "load_factor": vals[i + 1]} for i in range(0, len(vals) - 1, 2)]
                lf = [mm["load_factor"] for mm in modes]
                return self._result(True, "Buckling load factors: " + ", ".join(f"{v:.4g}" for v in lf)
                                          + ("  (first < 1: it buckles under the applied load)" if lf and lf[0] < 1 else ""),
                                    SwErrors.swSuccess, {"study": sname, "modes": modes, "load_factors": lf})
            lrm = get_attr_or_call(study, "LoadsAndRestraintsManager")
            e = byref_int(0)
            if action == "gravity":
                d = list(direction or [0, -1, 0])
                g = float(value if value is not None else 9.81)
                ax = max(range(3), key=lambda i: abs(d[i]))
                plane = {0: "Right", 1: "Top", 2: "Front"}[ax]
                ent = self._selected_objs(doc, [{"plane": plane}], unit)[0]
                grav, (code,) = com_out(lrm.AddGravity(ent, e), e)
                if grav is None or code:
                    return self._result(False, f"AddGravity failed (error {code})", SwErrors.swSimulationError)
                get_attr_or_call(grav, "GravityBeginEdit")
                grav.Unit = 0  # SI (m/s^2)
                grav.SetGravitationalAcclerationValues(0.0, 0.0, abs(g) if d[ax] > 0 else -abs(g))
                get_attr_or_call(grav, "GravityEndEdit")
                return self._result(True, f"Gravity {abs(g)} m/s^2 along {'+' if d[ax] > 0 else '-'}{'XYZ'[ax]} (normal to the "
                                          f"{plane} plane) in '{sname}'", SwErrors.swSuccess,
                                    {"study": sname, "g": abs(g), "axis": "XYZ"[ax], "sign": 1 if d[ax] > 0 else -1})
            if action == "centrifugal":
                if not axis or rpm is None:
                    return self._result(False, "centrifugal needs axis (an axis or cylindrical face) and rpm", SwErrors.swInvalidParameter)
                ent = self._selected_objs(doc, [axis], unit)[0]
                cf, (code,) = com_out(lrm.AddCentrifugalForce(ent, e), e)
                if cf is None or code:
                    return self._result(False, f"AddCentrifugalForce failed (error {code})", SwErrors.swSimulationError)
                get_attr_or_call(cf, "CFForceBeginEdit")
                set_err = None
                try:
                    cf.Unit = 0
                    cf.AngularVelocity = float(rpm) * 2.0 * math.pi / 60.0
                except Exception as ex:
                    set_err = ex
                get_attr_or_call(cf, "CFForceEndEdit")
                if set_err is not None:
                    return self._result(False, f"Centrifugal load added but its speed could not be set: {set_err}",
                                        SwErrors.swSimulationError)
                return self._result(True, f"Centrifugal load {rpm} rpm in '{sname}'", SwErrors.swSuccess, {"rpm": rpm})
            if action == "torque":
                if not faces or not axis or value is None:
                    return self._result(False, "torque needs faces, axis (an axis or the cylindrical face) and value (N*m)",
                                        SwErrors.swInvalidParameter)
                fs = self._selected_objs(doc, faces, unit)
                ax_e = self._selected_objs(doc, [axis], unit)[0]
                # a plain list, as add_study_load passes it (a SAFEARRAY VARIANT made Simulation throw)
                tq, (code,) = com_out(lrm.AddForce(2, fs, ax_e, e), e)
                if tq is None or code:
                    return self._result(False, f"AddForce(torque) failed (error {code})", SwErrors.swSimulationError)
                get_attr_or_call(tq, "ForceBeginEdit")
                tq.Unit = 0
                tq.NormalForceOrTorqueValue = float(value)
                get_attr_or_call(tq, "ForceEndEdit")
                return self._result(True, f"Torque {value} N*m on {len(fs)} face(s) in '{sname}'", SwErrors.swSuccess,
                                    {"value_nm": value, "faces": len(fs)})
            cm = get_attr_or_call(study, "ContactManager")
            if action == "global_contact":
                ct = _CONTACT.get(str(contact_type).lower())
                if ct is None:
                    return self._result(False, f"contact_type must be one of {list(_CONTACT)}", SwErrors.swInvalidParameter)
                cm.SetGlobalContact(ct, 0)
                return self._result(True, f"Global contact set to {contact_type} in '{sname}'", SwErrors.swSuccess,
                                    {"contact_type": contact_type})
            if action == "contact_set":
                ct = _CONTACT_SET.get(str(contact_type).lower())
                if ct is None or not faces or not targets:
                    return self._result(False, f"contact_set needs faces (source), targets and contact_type in {list(_CONTACT_SET)}",
                                        SwErrors.swInvalidParameter)
                src = self._selected_objs(doc, faces, unit)
                tgt = self._selected_objs(doc, targets, unit)
                n0 = int(get_attr_or_call(cm, "ContactSetCount") or 0)
                cs, (code,) = com_out(cm.CreateContactSet(ct, win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, src),
                                                          win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, tgt), e), e)
                n1 = int(get_attr_or_call(cm, "ContactSetCount") or 0)
                if cs is None or code or n1 <= n0:
                    why = {2: "no entities", 4: "pick faces, edges or vertices", 6: "only faces allowed",
                           7: "the same face was picked as source and target (coincident faces: pick away from the "
                              "overlap)", 9: "source and target faces must touch",
                           10: "bonded needs touching faces"}.get(int(code or 0), "")
                    return self._result(False, f"CreateContactSet failed (error {code}{': ' + why if why else ''})",
                                        SwErrors.swSimulationError)
                return self._result(True, f"Contact set ({contact_type}) between {len(src)} and {len(tgt)} face(s)",
                                    SwErrors.swSuccess, {"contact_sets": n1})
        except LookupError as ex:
            return self._result(False, str(ex), SwErrors.swSelectionError)
        except Exception as ex:
            logger.exception("fea_setup")
            return self._result(False, f"fea_setup {action} error: {ex}", SwErrors.swSimulationError)
        return self._result(False, "unhandled", SwErrors.swInvalidParameter)
