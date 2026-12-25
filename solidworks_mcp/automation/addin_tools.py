"""
Tools for two SolidWorks add-ins: `cam` (SOLIDWORKS CAM) and `flow_simulation` (Flow Simulation).

Measured live in SOLIDWORKS 2025 SP5:
- CAM: the add-in object must come from ISldWorks.GetAddInObject; a CoCreated one lives in this process and is empty.
  Its objects join several interfaces behind one IDispatch, so members are called by name (GetIDsOfNames).
- Flow: NIKCommonApi2.BaseApiObject -> LoadProductAPI2 -> Attach2RunningObject2(pid). RunProduct2 would start a
  second SolidWorks: never use it. Its objects live in this process and do not hold their parents: using a
  Parameter after its settings object is released is an access violation that kills the MCP server, and a
  document disconnects when the application object goes. A session therefore keeps every object until its end.
- A Flow project made from a template keeps the template's computational domain, and then nothing solves
  ("out of the computational domain") until ModelDoc.Rebuild resets the domain to the model.
"""
import logging
import os
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

import win32com.client

from ..constants import SwErrors
from ..core.com_compat import get_attr_or_call
from ..core.memory_watch import low_memory_text

logger = logging.getLogger(__name__)

CAM_ACTIONS = ("status", "extract_features", "operation_plan", "toolpaths", "run", "post")
FLOW_ACTIONS = ("status", "create_project", "add_condition", "add_goal", "delete", "settings", "run", "results")

_CAM_FEATURES = {0: "none", 1: "mill", 2: "turn", 3: "c-axis", 4: "wire edm"}
_CAM_MACHINES = {1: "mill", 3: "turn", 4: "mill-turn", 5: "wire edm"}

# condition: (nikBoundaryConditionTypes_e, nikParametersTypes_e of its value, unit)
FLOW_CONDITIONS = {
    "inlet_velocity": (2, 19, "m/s"), "inlet_volume_flow": (1, 18, "m^3/s"), "inlet_mass_flow": (0, 17, "kg/s"),
    "outlet_velocity": (7, 19, "m/s"), "outlet_volume_flow": (6, 18, "m^3/s"), "outlet_mass_flow": (5, 17, "kg/s"),
    "static_pressure": (10, 24, "Pa"), "total_pressure": (9, 25, "Pa"), "environment_pressure": (11, 9, "Pa"),
}
_FLOW_TEMPERATURE = 10
_FLOW_BC_TYPE = 41
# goal: (nikGoalParameters_e, unit)
FLOW_GOALS = {
    "static_pressure": (3, "Pa"), "total_pressure": (18, "Pa"), "dynamic_pressure": (19, "Pa"),
    "temperature": (4, "K"), "density": (5, "kg/m^3"), "mass_flow": (6, "kg/s"), "volume_flow": (17, "m^3/s"),
    "velocity": (21, "m/s"), "force": (37, "N"), "force_x": (10, "N"), "force_y": (11, "N"), "force_z": (12, "N"),
    "shear_force": (20, "N"), "heat_transfer_rate": (0, "W"),
}
_FLOW_CALCULATE = {"min": 0, "max": 1, "average": 2, "bulk_average": 3}
_FLOW_TOTALS = {"mass_flow", "volume_flow", "force", "force_x", "force_y", "force_z", "shear_force", "heat_transfer_rate"}
_FLOW_KINDS = {2: "condition", 3: "surface_source", 4: "volume_source", 5: "rotating_region", 8: "solid_material",
               11: "fluid_subdomain", 12: "surface_goal", 13: "volume_goal", 14: "local_mesh"}


class AddinError(Exception):
    def __init__(self, message: str, code: int = SwErrors.swInvalidCall):
        super().__init__(message)
        self.code = code


class ByName:
    """A COM object whose members are called by name. With `keep`, everything obtained from it stays referenced
    in that list until release_all."""

    def __init__(self, obj: Any, keep: Optional[List["ByName"]] = None):
        self.ole = getattr(obj, "_oleobj_", obj)
        self.keep = keep
        if keep is not None:
            keep.append(self)

    def __call__(self, name: str, *args: Any) -> Any:
        args = tuple(a.ole if isinstance(a, ByName) else a for a in args)
        res = self.ole.Invoke(self.ole.GetIDsOfNames(0, name), 0, 1 if args else 3, True, *args)
        return ByName(res, self.keep) if hasattr(res, "GetIDsOfNames") else res

    def put(self, name: str, value: Any) -> None:
        self.ole.Invoke(self.ole.GetIDsOfNames(0, name), 0, 4, 0, value)

    def get(self, name: str, default: Any = None) -> Any:
        try:
            return self(name)
        except Exception:
            return default


def _release_all(keep: List[ByName]) -> None:
    while keep:
        keep.pop().ole = None


def _collection(col: Any) -> List[ByName]:
    return [col("Item", i) for i in range(int(col("Count") or 0))] if isinstance(col, ByName) else []


def _enumerated(enum: Any) -> List[ByName]:
    out: List[ByName] = []
    if isinstance(enum, ByName):
        enum("Reset")
        item = enum("Next")
        while isinstance(item, ByName):
            out.append(item)
            item = enum("Next")
    return out


class AddinToolOperations:
    """Mixin: cam, flow_simulation."""

    def _addin_document(self, what: str, kinds: tuple = ("Part", "Assembly")) -> Any:
        doc, err = self.get_active_doc()
        if err:
            raise AddinError(err.get("message") or "no document open", err.get("error_code") or SwErrors.swNoActiveDocument)
        if self.get_document_type(doc) not in kinds:
            raise AddinError(f"{what} works on: {', '.join(kinds)}", SwErrors.swInvalidDocumentType)
        return doc

    # --- SOLIDWORKS CAM ------------------------------------------------------------------------------------

    def _cam_app(self) -> ByName:
        for attempt in (0, 1):
            addin = self._sw_app.GetAddInObject("CAMWorksAddin.MWAddin")
            app = get_attr_or_call(addin, "GetCWApp") if addin is not None else None
            if app is not None:
                return ByName(app)
            if attempt == 0:
                res = self.load_addin("cam")
                if not res.get("success"):
                    raise AddinError(f"SOLIDWORKS CAM is not available: {res.get('message')}")
        raise AddinError("SOLIDWORKS CAM loaded but gave no application object; restart_solidworks and retry")

    def _cam_state(self, app: ByName) -> Dict[str, Any]:
        doc = app("IGetActiveDoc")
        machine = doc("IGetMachine") if isinstance(doc, ByName) else None
        if not isinstance(machine, ByName):
            raise AddinError("SOLIDWORKS CAM has no machine for this document: open its CAM feature tree once and choose one")
        stock = machine.get("IGetWorkpiece")
        out: Dict[str, Any] = {
            "machine": machine.get("Name"), "machine_type": _CAM_MACHINES.get(machine.get("MachType"), "unknown"),
            "post_processor": machine.get("GetController"),
            "stock_material": stock.get("Material") if isinstance(stock, ByName) else None, "features": [], "operations": []}
        for setup in _collection(machine.get("IGetEnumSetups")):
            for f in _collection(setup.get("IGetEnumFeatures")):
                out["features"].append({"name": f.get("FeatureName"), "setup": setup.get("SetupName"),
                                        "kind": _CAM_FEATURES.get(f.get("FeatType"), "unknown"),
                                        "suppressed": bool(f.get("Suppressed"))})
        for setup in _collection(machine.get("IGetEnumOpSetups")):
            for o in _collection(setup.get("IGetEnumOperations")):
                tool = o.get("IGetTool")
                done = bool(o.get("GetIsToolpathGenerated"))
                out["operations"].append({
                    "name": o.get("OperationName"), "tool": tool.get("GetToolInfoString") if isinstance(tool, ByName) else None,
                    "tool_diameter_mm": tool.get("CutDiameter") if isinstance(tool, ByName) else None,
                    "toolpath": done, "time_min": round(float(o.get("ToolpathTotalTime") or 0.0), 4) if done else None})
        if any(o["toolpath"] for o in out["operations"]):
            out["total_time_min"] = round(float(machine.get("ToolpathTotalTime") or 0.0), 4)
        return out

    def cam(self, action: str, regenerate: bool = False, filepath: Optional[str] = None, overwrite: bool = False) -> Dict:
        """SOLIDWORKS CAM on the active document: features -> operation plan -> toolpaths -> NC program."""
        action = str(action or "").lower()
        if action not in CAM_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(CAM_ACTIONS)}", SwErrors.swInvalidParameter)
        try:
            self._addin_document("cam", ("Part",))
            app = self._cam_app()
            if action == "post":
                return self._cam_post(app, filepath, overwrite)
            if action in ("extract_features", "run"):
                app("ActiveDocEMF")
            if action in ("operation_plan", "run"):
                app("ActiveDocGOP", 2 if regenerate else 1)  # regenerate / keep the existing operations
            if action in ("toolpaths", "run"):
                app("ActiveDocGTP")
            data = self._cam_state(app)
            made = sum(1 for o in data["operations"] if o["toolpath"])
            msg = (f"{data['machine']}: {len(data['features'])} feature(s), {len(data['operations'])} operation(s), "
                   f"{made} with a toolpath" + (f", {data['total_time_min']} min in total" if "total_time_min" in data else ""))
            missing = {"extract_features": not data["features"], "operation_plan": not data["operations"],
                       "toolpaths": not made, "run": not made}.get(action, False)
            if missing:
                return self._result(False, f"SOLIDWORKS CAM made nothing for '{action}'. {msg}. It recognises prismatic "
                                           "milled features (holes, pockets, slots, bosses) and turned ones; toolpaths need "
                                           "an operation plan first ('run' does all three steps).", SwErrors.swInvalidCall, data)
            return self._result(True, msg, SwErrors.swSuccess, data)
        except AddinError as e:
            return self._result(False, str(e), e.code)
        except Exception as e:
            logger.exception("cam")
            return self._result(False, f"cam {action} error: {e}", SwErrors.swGeneralError)

    def _cam_post(self, app: ByName, filepath: Optional[str], overwrite: bool) -> Dict:
        if not filepath:
            return self._result(False, "post needs filepath, e.g. C:/.../part.nc", SwErrors.swInvalidParameter)
        path = os.path.abspath(filepath)
        if not os.path.isdir(os.path.dirname(path)):
            return self._result(False, f"folder does not exist: {os.path.dirname(path)}", SwErrors.swInvalidParameter)
        if os.path.exists(path) and not overwrite:
            return self._result(False, f"{path} exists: set overwrite=true or give another name", SwErrors.swInvalidParameter)
        state = self._cam_state(app)
        if not any(o["toolpath"] for o in state["operations"]):
            return self._result(False, "no toolpaths to post: call cam run first", SwErrors.swInvalidCall, state)
        started = time.time()
        app("IGetActiveDoc")("PostProcess", path)
        if not os.path.exists(path) or os.path.getsize(path) == 0 or os.path.getmtime(path) < started - 2.0:
            return self._result(False, "SOLIDWORKS CAM wrote no NC program", SwErrors.swGeneralError, state)
        with open(path, "r", errors="replace") as fh:
            lines = fh.read().splitlines()
        return self._result(True, f"NC program written: {path} ({len(lines)} lines, post {os.path.basename(str(state['post_processor']))}). "
                                  "Check it on a simulator before cutting: machine, post and tools are the CAM defaults "
                                  "unless the user set them.", SwErrors.swSuccess,
                            {"filepath": path, "lines": len(lines), "start": lines[:15], "post_processor": state["post_processor"],
                             "total_time_min": state.get("total_time_min")})

    # --- Flow Simulation -----------------------------------------------------------------------------------

    @contextmanager
    def _flow_session(self):
        """(sw document, Flow document, active project or None)"""
        doc = self._addin_document("flow_simulation")
        if not self._get_doc_path(doc):
            raise AddinError("save the model first: Flow Simulation keeps its files next to it")
        year = self._flow_year()
        try:
            base = ByName(win32com.client.Dispatch("NIKCommonApi2.BaseApiObject"))
            keep: List[ByName] = []
        except Exception:
            raise AddinError("Flow Simulation is not installed on this PC")
        res = self.load_addin("flow simulation")
        if not res.get("success"):
            raise AddinError(f"Flow Simulation is not available: {res.get('message')}")
        if not base("LoadProductAPI2", "Flow Simulation", year):
            raise AddinError(f"the Flow Simulation {year} API did not load")
        try:
            app = base("Attach2RunningObject2", int(get_attr_or_call(self._sw_app, "GetProcessID")))
            app = ByName(app.ole, keep) if isinstance(app, ByName) else None
            fdoc = app("ActiveDocument") if app else None
            if not isinstance(fdoc, ByName):
                raise AddinError("Flow Simulation did not connect to the active document; activate the model and retry")
            project = fdoc("ActiveConfiguration").get("GetFluidDynamicAnalysisProject")
            yield doc, fdoc, project if isinstance(project, ByName) else None
        finally:
            app = None
            _release_all(keep)
            base.get("UnloadProductAPI")

    def _flow_year(self) -> str:
        return str(1992 + int(str(get_attr_or_call(self._sw_app, "RevisionNumber")).split(".")[0]))

    @staticmethod
    def _flow_params(obj: ByName) -> Dict[int, ByName]:
        """{nikParametersTypes_e: Parameter}; read again after changing a type, which changes the list."""
        try:
            owner = obj("GetInterface", "IParametrizedFeature")
        except Exception:
            owner = obj  # GravitationSettings has EnumParameters itself
        return {int(p("Type")): p for p in _enumerated(owner("EnumParameters"))}

    def _flow_state(self, fdoc: ByName, project: Optional[ByName]) -> Dict[str, Any]:
        out: Dict[str, Any] = {"projects": list(fdoc.get("GetProjectNames") or []), "active_project": None}
        if project is None:
            return out
        dom = self._flow_params(project("ComputationalDomainSettings"))
        ctl = project("GetCalculationControlOptions")
        out.update({
            "active_project": project("Name"),
            "features": [{"name": f("Name"), "kind": _FLOW_KINDS.get(int(f("Type")), f"type {f('Type')}")}
                         for f in _enumerated(project("EnumFeatures"))],
            "domain_mm": {k: round(float(dom[t]("Value")) * 1000.0, 3) for k, t in
                          (("xmin", 1), ("xmax", 2), ("ymin", 3), ("ymax", 4), ("zmin", 5), ("zmax", 6)) if t in dom},
            "mesh_level": self._flow_params(project("GlobalMeshSettings"))[7].get("LongValue"),
            "max_iterations": ctl.get("MaximumIterations") if ctl.get("UseMaximumIterations") else None,
            "heat_in_solids": bool(project.get("EnableHeatTransferInSolids")),
            "gravity_m_s2": None})
        if project.get("EnableGravitation"):
            par = self._flow_params(project("GravitationSettings"))
            out["gravity_m_s2"] = [round(float(par[t]("Value")), 4) for t in (83, 84, 85)]
        return out

    def flow_simulation(self, action: str, name: Optional[str] = None, fluid: str = "water",
                        condition: Optional[str] = None, value: Optional[float] = None,
                        temperature_c: Optional[float] = None, faces: Optional[List] = None,
                        parameter: Optional[str] = None, calculate: str = "average", mesh_level: Optional[int] = None,
                        max_iterations: Optional[int] = None, gravity: Optional[List[float]] = None,
                        unit: Optional[str] = None) -> Dict:
        """Internal flow with SOLIDWORKS Flow Simulation: project, conditions, goals, solve, goal values."""
        action = str(action or "").lower()
        if action not in FLOW_ACTIONS:
            return self._result(False, f"action must be one of: {', '.join(FLOW_ACTIONS)}", SwErrors.swInvalidParameter)
        bad = self._flow_bad_arguments(action, name, fluid, condition, value, faces, parameter, calculate)
        if bad:
            return self._result(False, bad, SwErrors.swInvalidParameter)
        try:
            with self._flow_session() as (doc, fdoc, project):
                if action == "status":
                    data = self._flow_state(fdoc, project)
                    return self._result(True, f"Active Flow Simulation project: {data['active_project'] or 'none'}"
                                              f" (projects: {', '.join(data['projects']) or 'none'})", SwErrors.swSuccess, data)
                if action == "create_project":
                    return self._flow_create(fdoc, str(name), fluid)
                if project is None:
                    raise AddinError("no Flow Simulation project in the active configuration: call create_project first")
                if action not in ("results",) and project.get("AutomaticRebuild"):
                    # Left on, every later change of the model opens two or more Flow Simulation dialogs that block
                    # SolidWorks (reset the domain? reset the mesh? rebuild errors). run rebuilds the project itself.
                    project.put("AutomaticRebuild", False)
                if action == "add_condition":
                    return self._flow_add_condition(doc, project, condition, value, temperature_c, faces, name, unit)
                if action == "add_goal":
                    return self._flow_add_goal(doc, project, parameter, calculate, faces, name, unit)
                if action == "delete":
                    return self._flow_delete(project, str(name))
                if action == "settings":
                    return self._flow_settings(fdoc, project, mesh_level, max_iterations, gravity)
                if action == "run":
                    return self._flow_run(fdoc, project)
                return self._flow_results(project)
        except AddinError as e:
            return self._result(False, str(e), e.code)
        except Exception as e:
            logger.exception("flow_simulation")
            return self._result(False, f"flow_simulation {action} error: {e}", SwErrors.swGeneralError)

    @staticmethod
    def _flow_bad_arguments(action, name, fluid, condition, value, faces, parameter, calculate) -> Optional[str]:
        if action in ("create_project", "delete") and not name:
            return f"{action} needs name"
        if action == "create_project" and str(fluid).lower() not in ("water", "air"):
            return "fluid must be water or air"
        if action == "add_condition":
            if condition not in FLOW_CONDITIONS:
                return f"condition must be one of: {', '.join(FLOW_CONDITIONS)}"
            if not faces:
                return "add_condition needs faces: the inner face of the lid that closes the opening"
            if value is None and FLOW_CONDITIONS[condition][2] != "Pa":
                return f"{condition} needs value in {FLOW_CONDITIONS[condition][2]}"
        if action == "add_goal":
            if parameter not in FLOW_GOALS:
                return f"parameter must be one of: {', '.join(FLOW_GOALS)}"
            if not faces:
                return "add_goal needs faces"
            if calculate not in _FLOW_CALCULATE:
                return f"calculate must be one of: {', '.join(_FLOW_CALCULATE)}"
        return None

    def _flow_create(self, fdoc: ByName, name: str, fluid: str) -> Dict:
        if name in list(fdoc.get("GetProjectNames") or []):
            raise AddinError(f"a project named '{name}' already exists")
        folder = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "COSMOS Applications",
                              f"Flow Simulation {self._flow_year()}", "template")
        template = os.path.join(folder, f"internal_{fluid.lower()}.fwp")
        if not os.path.exists(template):
            raise AddinError(f"Flow Simulation template not found: {template}", SwErrors.swFileNotFoundError)
        project = fdoc("CreateProjectFromTemplate", template, name)
        if not isinstance(project, ByName):
            raise AddinError("Flow Simulation did not create the project")
        project.put("AutomaticRebuild", False)
        fdoc("Rebuild", True, False, True, True, True)  # fit the domain to this model
        data = self._flow_state(fdoc, project)
        return self._result(True, f"Flow Simulation project '{name}' created: internal flow, {fluid}. The flow space must be "
                                  "closed (a lid on every opening).", SwErrors.swSuccess, data)

    def _flow_references(self, doc: Any, feature: ByName, faces: List, unit: Optional[str]) -> None:
        err = self._select_model_refs(faces, unit)
        if err:
            raise AddinError(err.get("message"), err.get("error_code") or SwErrors.swSelectionError)
        n = feature("GetInterface", "ITopologyBasedFeature")("UpdateReferenciesFromSelection", 0)
        doc.ClearSelection2(True)
        if not n:
            raise AddinError("Flow Simulation took none of the faces", SwErrors.swSelectionError)

    def _flow_add(self, project: ByName, feature: ByName, name: Optional[str]) -> str:
        if name:
            if any(f("Name") == name for f in _enumerated(project("EnumFeatures"))):
                raise AddinError(f"the project already has something named '{name}'")
            feature("SetName", str(name))
        before = {f("Name") for f in _enumerated(project("EnumFeatures"))}
        if not project("AddTemporaryFeature", feature):
            raise AddinError("Flow Simulation refused it")
        new = [f("Name") for f in _enumerated(project("EnumFeatures")) if f("Name") not in before]
        if not new:
            raise AddinError("Flow Simulation reported success but the project has nothing new")
        return new[0]

    def _flow_add_condition(self, doc, project, condition, value, temperature_c, faces, name, unit) -> Dict:
        kind, param, val_unit = FLOW_CONDITIONS[condition]
        feat = project("CreateTemporaryFeature", 2)
        self._flow_references(doc, feat, faces, unit)
        if self._flow_params(feat)[_FLOW_BC_TYPE]("SetLongValue", kind):
            raise AddinError(f"Flow Simulation refused the condition type {condition}")
        for ptype, val in ((param, value), (_FLOW_TEMPERATURE, None if temperature_c is None else temperature_c + 273.15)):
            if val is None:
                continue
            p = self._flow_params(feat).get(ptype)
            if p is None:
                raise AddinError(f"{condition} has no {'temperature' if ptype == _FLOW_TEMPERATURE else 'value'} to set in "
                                 "this project", SwErrors.swInvalidParameter)
            code = p("SetValue", float(val))
            if code:
                raise AddinError(f"Flow Simulation refused the value {val} (error {code})", SwErrors.swInvalidParameter)
        made = self._flow_add(project, feat, name)
        shown = f"{value} {val_unit}" if value is not None else "default pressure (101325 Pa)"
        return self._result(True, f"Condition '{made}' added: {condition} = {shown} on {len(faces)} face(s)", SwErrors.swSuccess,
                            {"name": made, "condition": condition, "value": value, "value_unit": val_unit, "faces": len(faces)})

    def _flow_add_goal(self, doc, project, parameter, calculate, faces, name, unit) -> Dict:
        feat = project("CreateTemporaryFeature", 12)
        self._flow_references(doc, feat, faces, unit)
        goal = feat("GetInterface", "IParameterGoal")
        if goal("SetParameter", FLOW_GOALS[parameter][0]):
            raise AddinError(f"Flow Simulation refused the goal parameter {parameter}")
        if parameter not in _FLOW_TOTALS and goal("SetValueToCalculate", _FLOW_CALCULATE[calculate]):
            raise AddinError(f"{parameter} has no '{calculate}' value", SwErrors.swInvalidParameter)
        made = self._flow_add(project, feat, name)
        return self._result(True, f"Goal '{made}' added: {parameter}" + ("" if parameter in _FLOW_TOTALS else f" ({calculate})"),
                            SwErrors.swSuccess, {"name": made, "parameter": parameter, "unit": FLOW_GOALS[parameter][1]})

    def _flow_delete(self, project: ByName, name: str) -> Dict:
        feats = _enumerated(project("EnumFeatures"))
        hit = next((f for f in feats if str(f("Name")).lower() == name.lower()), None)
        if hit is None:
            raise AddinError(f"nothing named '{name}' (there are: {', '.join(str(f('Name')) for f in feats) or 'none'})",
                             SwErrors.swInvalidParameter)
        hit("Delete")
        if any(str(f("Name")).lower() == name.lower() for f in _enumerated(project("EnumFeatures"))):
            raise AddinError(f"Flow Simulation kept '{name}'")
        return self._result(True, f"'{name}' deleted from the project", SwErrors.swSuccess)

    def _flow_settings(self, fdoc, project, mesh_level, max_iterations, gravity) -> Dict:
        if mesh_level is None and max_iterations is None and gravity is None:
            raise AddinError("settings needs mesh_level, max_iterations or gravity", SwErrors.swInvalidParameter)
        if mesh_level is not None and self._flow_params(project("GlobalMeshSettings"))[7]("SetLongValue", int(mesh_level)):
            raise AddinError(f"Flow Simulation refused mesh_level {mesh_level}", SwErrors.swInvalidParameter)
        if max_iterations is not None:
            ctl = project("GetCalculationControlOptions")
            ctl.put("UseMaximumIterations", True)
            ctl.put("MaximumIterations", int(max_iterations))
        if gravity is not None:
            project.put("EnableGravitation", any(gravity))
            if any(gravity):
                par = self._flow_params(project("GravitationSettings"))
                for t, v in zip((83, 84, 85), gravity):
                    par[t]("SetValue", float(v))
        data = self._flow_state(fdoc, project)
        for key, want in (("mesh_level", mesh_level), ("max_iterations", max_iterations),
                          ("gravity_m_s2", [round(float(v), 4) for v in gravity] if gravity and any(gravity) else None)):
            if want is not None and data[key] != want:
                return self._result(False, f"Flow Simulation kept {key} = {data[key]}", SwErrors.swGeneralError, data)
        return self._result(True, "Settings changed", SwErrors.swSuccess, data)

    def _flow_run(self, fdoc: ByName, project: ByName) -> Dict:
        feats = [int(f("Type")) for f in _enumerated(project("EnumFeatures"))]
        if feats.count(2) < 2:
            raise AddinError(f"the project has {feats.count(2)} condition(s): an internal flow needs an inlet and an outlet")
        # The domain is fitted to the model each time: after a change of the model an old one would clip it unnoticed.
        # The first pass fits it but still checks the conditions against the old one, so the second decides.
        for _ in range(2):
            fdoc("Rebuild", True, False, True, True, True)
            problem = str(project.get("GetLastRebuildError") or "").strip()
            if not problem:
                break
        if "boundary between solid and fluid" in problem or "computational domain" in problem:
            problem += (" That face does not touch the fluid. Either the flow space is not closed (every opening needs a "
                        "solid lid, without gaps) or the condition is not on the inner face of its lid.")
        if problem:
            raise AddinError(f"Flow Simulation cannot run this project: {problem}")
        started = time.time()
        solved = project("Solve2", True, True, True, False)
        seconds = round(time.time() - started, 1)
        if not solved:
            raise AddinError("Flow Simulation did not solve. Usual causes: the flow space is not closed (a lid is missing or "
                             "does not touch), a condition is not on a face wetted by the fluid, or memory ran out. "
                             + low_memory_text())
        res = self._flow_results(project)
        if res.get("success"):
            res["message"] = f"Solved in {seconds} s. {res['message']}"
        return res

    def _flow_results(self, project: ByName) -> Dict:
        handler = project("CreateResultHandler")
        try:
            handler("LoadLastResults")
            goals = _enumerated(handler("GetGoalsCalculationResults2")("GetGoalsEnum"))
        except Exception:
            raise AddinError("this project has no results: call run first")
        units = {}
        for f in _enumerated(project("EnumFeatures")):
            if int(f("Type")) in (12, 13):
                code = f("GetInterface", "IParameterGoal").get("Parameter")
                units[f("Name")] = next(((k, u) for k, (c, u) in FLOW_GOALS.items() if c == code), (None, None))
        rows = []
        for g in goals:
            if g("IsServiceGoal"):
                continue
            goal_name = g("GetGoalName")
            par, u = units.get(goal_name, (None, None))
            rows.append({"goal": goal_name, "parameter": par, "value": g("GetLastCalculatedValue"), "unit": u or "SI"})
        text = "; ".join(f"{r['goal']} = {r['value']:.8g} {r['unit']}" for r in rows) or "no goals defined (add_goal, then run)"
        return self._result(True, text, SwErrors.swSuccess, {
            "project": project("Name"), "goals": rows, "sign": "flow out of the fluid space is negative"})
