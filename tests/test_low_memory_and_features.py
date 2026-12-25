"""Offline tests: memory gate, face splitting, and argument checks of the features added on 25 December 2026."""
import inspect

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation.thermal import ThermalOperations
from solidworks_mcp.core import memory_watch
from solidworks_mcp.tool_schemas import tool_definitions, validate_tool_arguments

LOW = {"total_mb": 7561, "free_mb": 300, "commit_free_mb": 2000, "low": True}


@pytest.fixture
def low(monkeypatch):
    monkeypatch.delenv("SW_MCP_LOW_MEMORY_CHECK", raising=False)
    monkeypatch.setattr(server, "_low_memory_warned_at", None)
    monkeypatch.setattr(memory_watch, "system_memory", lambda: LOW)


def test_heavy_call_is_held_once(low):
    text = server._low_memory_stop("mesh_and_run_simulation", {})
    assert "300 MB" in text and "iterative" in text
    assert server._low_memory_stop("mesh_and_run_simulation", {}) is None
    assert server._low_memory_stop("open_document", {"filepath": "a.sldasm"}) is None


def test_light_calls_and_switch(low, monkeypatch):
    assert server._low_memory_stop("list_open_documents", {}) is None
    assert server._low_memory_stop("open_document", {"filepath": "a.sldprt"}) is None
    monkeypatch.setenv("SW_MCP_LOW_MEMORY_CHECK", "0")
    assert server._low_memory_stop("mesh_and_run_simulation", {}) is None


def test_enough_memory_no_text():
    assert memory_watch.low_memory_text({"total_mb": 32000, "free_mb": 9000, "commit_free_mb": 9000, "low": False}) == ""
    real = memory_watch.system_memory()
    assert set(real) == {"total_mb", "free_mb", "commit_free_mb", "low"}


class Plane:
    def Select2(self, *_):
        return True


class Split(ThermalOperations):
    """SolidWorks stand-in: a split fails when the selection holds a face from `bad`."""

    def __init__(self, faces, bad=()):
        self.left, self.bad, self.sel, self.calls = list(faces), set(bad), [], 0

    def _faces_across(self, doc, axis_i, at_m, bodies):
        op = self

        class Face:
            def __init__(self, k):
                self.k = k

            def Select4(self, *_):
                op.sel.append(self.k)
        return [((k, 0, 0, 0, 0, 0), Face(k)) for k in self.left]

    def ClearSelection2(self, _):
        self.sel = []

    def CreateSelectData(self):
        return type("D", (), {})()

    def InsertSplitLineIntersect(self, _):
        self.calls += 1
        if set(self.sel) & self.bad:
            return None
        self.left = [k for k in self.left if k not in self.sel]
        return object()

    def go(self, deadline=float("inf")):
        return self._split_at_plane(self, self, self, Plane(), 0, 0.0, None, deadline)


def test_split_all_at_once():
    s = Split(range(1, 9))
    feats, refused, n = s.go()
    assert (len(feats), refused, n, s.calls) == (1, [], 8, 1)


def test_one_bad_face_does_not_stop_the_others():
    s = Split(range(1, 9), bad={3})
    feats, refused, n = s.go()
    assert n == 8 and len(refused) == 1 and s.left == [3] and feats


def test_nothing_crossing_and_time_up():
    assert Split([]).go() == ([], [], 0)
    feats, refused, n = Split([1, 2]).go(deadline=float("-inf"))
    assert not feats and len(refused) == 2 and n == 2


@pytest.mark.parametrize("name, args", [
    ("body_edit", {"action": "intersect", "bodies": [1], "planes": ["Top"], "regions": "internal", "exclude": [2]}),
    ("sheet_metal_edit", {"action": "corner_relief", "relief": "circular", "size": 6}),
    ("sheet_metal_edit", {"action": "tab_and_slot", "edges": [{"edge": [0, 0, 0]}], "face": {"face": [0, 0, 3]}, "count": 3}),
    ("fea_setup", {"action": "remote_load", "faces": [{"face": [0, 0, 1]}], "point": [0, 0, 9], "force": [0, 1, 0]}),
    ("fea_setup", {"action": "bearing_load", "faces": [{"face": [0, 0, 1]}], "direction": [0, 1, 0], "value": 5}),
    ("open_document", {"filepath": "a.sldasm", "load_mode": "lightweight"}),
])
def test_new_arguments_pass_the_schema(name, args):
    assert validate_tool_arguments(name, args) is None


def test_every_schema_argument_reaches_the_tool():
    """A new argument missing from the route would be dropped without a word."""
    from solidworks_mcp.server import sw_automation
    for tool in ("body_edit", "sheet_metal_edit", "fea_setup", "open_document"):
        schema = next(t for t in tool_definitions() if t.name == tool).input_schema["properties"]
        got = {}
        fn = getattr(sw_automation, tool)
        params = set(inspect.signature(fn).parameters)
        assert set(schema) <= params, set(schema) - params
        orig = type(sw_automation).__dict__.get(tool)
        try:
            setattr(sw_automation, tool, lambda *a, **k: got.update(inspect.signature(fn).bind(*a, **k).arguments) or {})
            server._TOOL_HANDLERS[tool]({k: f"<{k}>" for k in schema})
        finally:
            delattr(sw_automation, tool)
        assert orig is type(sw_automation).__dict__.get(tool)
        assert {k: got.get(k) for k in schema} == {k: f"<{k}>" for k in schema}



@pytest.mark.parametrize("state, old_answer, expected", [(1, True, False), (0, True, True), (2, False, False), (None, True, True)])
def test_lightweight_component_is_not_suppressed(state, old_answer, expected):
    from solidworks_mcp.core.com_compat import component_suppressed
    comp = type("C", (), {"GetSuppression2": state, "IsSuppressed": old_answer})()
    assert component_suppressed(comp) is expected
