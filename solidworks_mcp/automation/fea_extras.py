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

FEA_ACTIONS = ("gravity", "torque", "centrifugal", "remote_load", "bearing_load", "global_contact", "contact_set", "frequencies", "buckling_factors")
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

    def _cylinder(self, face) -> tuple:
        surf = get_attr_or_call(face, "GetSurface")
        if surf is None or not get_attr_or_call(surf, "IsCylinder"):
            raise LookupError("bearing_load needs cylindrical faces")
        p = list(get_attr_or_call(surf, "CylinderParams"))
        return p[:3], p[3:6]

    def _bearing_coordinate_system(self, doc, origin, z, x) -> Any:
        """A coordinate system feature at origin with these Z and X axes (unit vectors), checked by reading it back."""
        y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
        r = [[x[i], y[i], z[i]] for i in range(3)]  # columns are the axes
        # SolidWorks turns about X, then Y, then Z of the moving axes (R = Rx Ry Rz), angles 0..2 pi.
        ay = math.asin(max(-1.0, min(1.0, r[0][2])))
        if abs(math.cos(ay)) > 1e-6:
            ax, az = math.atan2(-r[1][2], r[2][2]), math.atan2(-r[0][1], r[0][0])
        else:  # Z along the global X axis: only the sum of the other two angles counts
            ax, az = math.atan2(r[2][1], r[1][1]), 0.0
        doc.ClearSelection2(True)
        feat = doc.FeatureManager.CreateCoordinateSystemUsingNumericalValues(
            True, origin[0], origin[1], origin[2], True, *[v % (2 * math.pi) for v in (ax, ay, az)])
        if feat is not None:
            t = doc.Extension.GetCoordinateSystemTransformByName(str(get_attr_or_call(feat, "Name")))
            a = list(get_attr_or_call(t, "ArrayData") or []) if t is not None else []
            if len(a) >= 9 and all(abs(a[i] - x[i]) < 1e-5 and abs(a[6 + i] - z[i]) < 1e-5 for i in range(3)):
                return feat
            feat.Select2(False, 0)
            doc.Extension.DeleteSelection2(0)
        raise RuntimeError("could not create a coordinate system along the bearing axis")

    def _remote_load(self, doc, lrm, sname, faces, point, force, moment, connection, unit) -> Dict:
        conn = {"rigid": 0, "distributed": 1}.get(str(connection).lower())
        if not faces or not point or not (force or moment) or conn is None:
            return self._result(False, "remote_load needs faces, point [x, y, z] (where the load acts), force [Fx, Fy, Fz] N "
                                       "and/or moment [Mx, My, Mz] N*m, and connection rigid or distributed",
                                SwErrors.swInvalidParameter)
        f, mo = [float(v) for v in force or (0, 0, 0)], [float(v) for v in moment or (0, 0, 0)]
        if not any(f) and not any(mo):
            return self._result(False, "remote_load: force and moment are all zero", SwErrors.swInvalidParameter)
        fs = self._selected_objs(doc, faces, unit)
        p = [self._units.to_meters(float(v), unit) for v in point]
        e = byref_int(0)
        rl, (code,) = com_out(lrm.AddRemoteLoad(1 if conn == 0 else 0, fs, 2, p[0], p[1], p[2], e), e)
        if rl is None or code:
            return self._result(False, f"AddRemoteLoad failed (error {code})", SwErrors.swSimulationError)
        get_attr_or_call(rl, "RemoteLoadBeginEdit")
        coupled = False
        try:
            coupled = bool(get_attr_or_call(rl, "AllowDistributedCoupling2"))
            if coupled:
                rl.ConnectionType = conn
                if conn == 1:
                    rl.WeightingFactor = 0
                rl.ForceUnit = 0
                rl.MomentUnit = 0
                c = [1 if v else 0 for v in f]
                rl.SetForceOrTranslationValuesEx2(any(f), c[0], f[0], c[1], f[1], c[2], f[2])
                c = [1 if v else 0 for v in mo]
                rl.SetMomentOrRotationValuesEx2(any(mo), c[0], mo[0], c[1], mo[1], c[2], mo[2])
            else:
                rl.ForceOrTranslationUnit = 0
                rl.MomentOrRotationUnit = 0
                rl.SetForceOrTranslationValues2(any(f), bool(f[0]), f[0], bool(f[1]), f[1], bool(f[2]), f[2])
                rl.SetMomentOrRotationValues2(any(mo), bool(mo[0]), mo[0], bool(mo[1]), mo[1], bool(mo[2]), mo[2])
        finally:
            done = get_attr_or_call(rl, "RemoteLoadEndEdit")
        if done:
            return self._result(False, f"SolidWorks refused the remote load (RemoteLoadEndEdit error {done}); delete the "
                                       "unfinished load from the study", SwErrors.swSimulationError)
        return self._result(True, f"Remote load F={f} N, M={mo} N*m at {list(point)} on {len(fs)} face(s) in '{sname}' "
                                  f"({connection})", SwErrors.swSuccess,
                            {"force_n": f, "moment_nm": mo, "point": list(point), "faces": len(fs),
                             "connection": connection if coupled else "direct"})

    def _bearing_load(self, doc, lrm, sname, faces, direction, value, distribution, unit) -> Dict:
        dist = {"sinusoidal": 0, "parabolic": 1}.get(str(distribution).lower())
        if not faces or not direction or not value or dist is None:
            return self._result(False, "bearing_load needs faces (cylindrical), direction [x, y, z] the shaft pushes in, "
                                       "value (N) and distribution sinusoidal or parabolic", SwErrors.swInvalidParameter)
        fs = self._selected_objs(doc, faces, unit)
        origin, z = self._cylinder(fs[0])
        for other in fs[1:]:
            o2, z2 = self._cylinder(other)
            d = [o2[i] - origin[i] for i in range(3)]
            along = sum(d[i] * z[i] for i in range(3))
            if abs(abs(sum(z[i] * z2[i] for i in range(3))) - 1.0) > 1e-6 or \
                    math.sqrt(sum((d[i] - along * z[i]) ** 2 for i in range(3))) > 1e-5:
                return self._result(False, "bearing_load: the cylindrical faces must share one axis", SwErrors.swInvalidParameter)
        n = math.sqrt(sum(float(v) ** 2 for v in direction))
        if n < 1e-12:
            return self._result(False, "bearing_load: direction is zero", SwErrors.swInvalidParameter)
        u = [float(v) / n for v in direction]
        axial = sum(u[i] * z[i] for i in range(3))
        if abs(axial) > 0.01:
            return self._result(False, "bearing_load acts across the axis: direction has a part along it. Use add_study_load "
                                       "force on a shoulder face for the axial part.", SwErrors.swInvalidParameter)
        x = [u[i] - axial * z[i] for i in range(3)]
        n = math.sqrt(sum(v * v for v in x))
        x = [v / n for v in x]
        cs = self._bearing_coordinate_system(doc, origin, z, x)
        doc.ClearSelection2(True)
        e = byref_int(0)
        bl, (code,) = com_out(lrm.AddBearingLoad(cs, fs, e), e)
        if bl is None or code:
            cs.Select2(False, 0)
            doc.Extension.DeleteSelection2(0)
            return self._result(False, f"AddBearingLoad failed (error {code})", SwErrors.swSimulationError)
        get_attr_or_call(bl, "BearingLoadBeginEdit")
        try:
            bl.BearingLoadUnit = 0
            bl.DistributionType = dist
            bl.Direction = 0
            bl.XDirectionValue = abs(float(value))
            bl.XDirectionReverse2 = float(value) < 0
        finally:
            done = get_attr_or_call(bl, "BearingLoadEndEdit")
        if done:
            return self._result(False, f"SolidWorks refused the bearing load (BearingLoadEndEdit error {done})",
                                SwErrors.swSimulationError)
        name = str(get_attr_or_call(cs, "Name"))
        return self._result(True, f"Bearing load {value} N along {[round(v, 4) for v in x]} on {len(fs)} face(s) in "
                                  f"'{sname}' (coordinate system '{name}' added)", SwErrors.swSuccess,
                            {"value_n": value, "direction": x, "faces": len(fs), "coordinate_system": name,
                             "distribution": distribution})

    def fea_setup(self, action: str, direction: Optional[List[float]] = None, value: Optional[float] = None,
                  faces: Optional[List[Dict[str, Any]]] = None, axis: Optional[Dict[str, Any]] = None,
                  targets: Optional[List[Dict[str, Any]]] = None, contact_type: str = "bonded",
                  rpm: Optional[float] = None, study_name: Optional[str] = None, unit: Optional[str] = None,
                  point: Optional[List[float]] = None, force: Optional[List[float]] = None,
                  moment: Optional[List[float]] = None, connection: str = "distributed",
                  distribution: str = "sinusoidal") -> Dict:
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
            if action == "remote_load":
                return self._remote_load(doc, lrm, sname, faces, point, force, moment, connection, unit)
            if action == "bearing_load":
                return self._bearing_load(doc, lrm, sname, faces, direction, value, distribution, unit)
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
