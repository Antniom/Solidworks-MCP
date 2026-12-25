"""Offline tests of the cam and flow_simulation tools, with stand-ins for the COM objects."""
import pytest

from solidworks_mcp import server
from solidworks_mcp.automation import addin_tools as at
from solidworks_mcp.tool_schemas import tool_definitions


class FakeOle:
    """An IDispatch whose members are a dict."""

    def __init__(self, **members):
        self.m, self.names, self.log = members, list(members), []

    def GetIDsOfNames(self, _lcid, name):
        if name not in self.names:
            raise RuntimeError("Unknown name.")
        return self.names.index(name)

    def Invoke(self, i, _lcid, flags, _want, *args):
        name = self.names[i]
        self.log.append((name, flags, args))
        v = self.m[name]
        if flags == 4:
            self.m[name] = args[0]
            return None
        return v(*args) if callable(v) else v


class Ops(at.AddinToolOperations):
    def _result(self, ok, message, code=0, data=None):
        return {"success": ok, "message": message, "error_code": code, "data": data}


def enum(*items):
    it = []

    def nxt():
        return it.pop(0) if it else None
    return FakeOle(Reset=lambda: it.__init__(items), Next=nxt)


def test_session_keeps_every_object_until_release():
    """A child used after its parent is released is an access violation that kills the server."""
    child = FakeOle(Value=3.0)
    keep = []
    root = at.ByName(FakeOle(Get=lambda: child), keep)
    assert root("Get")("Value") == 3.0
    assert len(keep) == 2
    at._release_all(keep)
    assert keep == [] and root.ole is None


def test_by_name_passes_raw_objects_and_puts():
    ole = FakeOle(Add=lambda x: x, Flag=False)
    obj, arg = at.ByName(ole), at.ByName(FakeOle())
    assert obj("Add", arg).ole is arg.ole
    obj.put("Flag", True)
    assert obj("Flag") is True and obj.get("Nope", 7) == 7


def test_enumerated():
    assert [f("N") for f in at._enumerated(at.ByName(enum(FakeOle(N=1), FakeOle(N=2))))] == [1, 2]
    assert at._enumerated(None) == []


@pytest.mark.parametrize("kw, text", [
    ({"action": "nope"}, "action must be"),
    ({"action": "create_project"}, "needs name"),
    ({"action": "add_condition", "condition": "inlet_velocity", "faces": [{"face": [0, 0, 0]}]}, "needs value in m/s"),
    ({"action": "add_condition", "condition": "static_pressure"}, "needs faces"),
    ({"action": "add_goal", "parameter": "speed", "faces": [{"face": [0, 0, 0]}]}, "parameter must be"),
])
def test_flow_arguments_refused_before_touching_solidworks(kw, text):
    res = Ops().flow_simulation(**kw)
    assert not res["success"] and text in res["message"]
    assert res["error_code"] not in (1, 3, 4, 106, 109, 115, 116, 998, 999)


def project(errors, solves=True):
    """Flow project with two conditions whose rebuilds report `errors` in turn."""
    calls = []
    errs = list(errors)
    state = {"e": ""}

    def rebuild(*a):
        calls.append(a)
        state["e"] = errs.pop(0) if errs else ""
        return True
    proj = FakeOle(EnumFeatures=lambda: enum(FakeOle(Type=2), FakeOle(Type=2)), GetLastRebuildError=lambda: state["e"],
                   Solve2=lambda *a: solves)
    return at.ByName(FakeOle(Rebuild=rebuild)), at.ByName(proj), calls


def test_run_rebuilds_twice_after_a_model_change(monkeypatch):
    ops = Ops()
    monkeypatch.setattr(ops, "_flow_results", lambda p: ops._result(True, "goals"), raising=False)
    fdoc, proj, calls = project(["Face<10> is out of the computational domain.", ""])
    res = ops._flow_run(fdoc, proj)
    assert res["success"] and len(calls) == 2 and all(c[0] is True for c in calls)


def test_run_explains_an_open_flow_space():
    fdoc, proj, _ = project(["Face<1> is not laying on the boundary between solid and fluid region."] * 2)
    with pytest.raises(at.AddinError, match="solid lid"):
        Ops()._flow_run(fdoc, proj)


def test_failed_solve_is_a_failure():
    fdoc, proj, _ = project([], solves=False)
    with pytest.raises(at.AddinError, match="did not solve"):
        Ops()._flow_run(fdoc, proj)


def test_cam_post_checks_the_path_first(tmp_path):
    ops = Ops()
    assert "needs filepath" in ops._cam_post(None, None, False)["message"]
    assert "folder" in ops._cam_post(None, str(tmp_path / "no" / "a.nc"), False)["message"]
    old = tmp_path / "a.nc"
    old.write_text("keep")
    assert "overwrite" in ops._cam_post(None, str(old), False)["message"] and old.read_text() == "keep"


def test_schemas_match_the_code():
    tools = {t.name: (getattr(t, "inputSchema", None) or t.input_schema)["properties"] for t in tool_definitions()}
    flow = tools["flow_simulation"]
    assert set(tools["cam"]["action"]["enum"]) == set(at.CAM_ACTIONS)
    assert set(flow["action"]["enum"]) == set(at.FLOW_ACTIONS)
    assert set(flow["condition"]["enum"]) == set(at.FLOW_CONDITIONS)
    assert set(flow["parameter"]["enum"]) == set(at.FLOW_GOALS)
    assert {"cam", "flow_simulation"} <= set(server._TOOL_HANDLERS)


def test_solve_gets_the_long_timeout_and_memory_gate():
    cfg = type("Cfg", (), {"simulation_timeout": 3600.0, "rebuild_timeout": 300.0, "default_timeout": 60.0})()
    assert server.get_tool_timeout("flow_simulation", cfg, {"action": "run"}) == 3600.0
    assert server.get_tool_timeout("cam", cfg, {"action": "run"}) == 3600.0
    assert server.get_tool_timeout("flow_simulation", cfg, {"action": "status"}) == 300.0
    assert server._is_memory_heavy("flow_simulation", {"action": "run"})
    assert not server._is_memory_heavy("flow_simulation", {"action": "status"})
