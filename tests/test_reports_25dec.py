"""Regression tests for the Firestore reports of 11-24 December 2026 (offline)."""
import os
import re

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation.base import is_rpc_disconnect_error
from solidworks_mcp.automation.features import FeatureOperations
from solidworks_mcp.automation.sustainability import SustainabilityError
from solidworks_mcp.automation.toolbox import ToolboxOperations
from solidworks_mcp.constants import SwErrors
from solidworks_mcp.core import fs_policy, issue_reporter, mecagent_runner


class FakeEquationMgr:
    """IEquationMgr as SolidWorks behaves: any add or edit that leaves an unresolved name is refused."""

    def __init__(self, texts):
        self.t = list(texts)
        self._oleobj_ = self

    def GetIDsOfNames(self, *_):
        return 8

    def Invoke(self, _id, _lcid, _flags, _res, index, text):
        self._try(self.t[:index] + [text] + self.t[index + 1:])

    def _try(self, new):
        if any(")" in x and "(" not in x for x in new):
            return False
        names = {x.split("=")[0].strip().strip('"') for x in new}
        if any(r not in names for x in new for r in re.findall(r'"([^"]+)"', x.split("=", 1)[1])):
            return False
        self.t = new
        return True

    def GetCount(self):
        return len(self.t)

    def Equation(self, i):
        return self.t[i]

    def Delete(self, i):
        del self.t[i]

    def Add2(self, i, text, _solve):
        i = len(self.t) if i < 0 else i
        return i if self._try(self.t[:i] + [text] + self.t[i:]) else -1


EQS = ['"WB" = 100', '"ENC" = 174', '"HALF" = "WB"/2+1', '"Q" = "HALF"*2']


def test_equation_edited_in_place_keeps_dependents():
    q = FakeEquationMgr(EQS)
    assert FeatureOperations._put_equation(q, 0, '"WB" = 110')
    assert q.t == ['"WB" = 110'] + EQS[1:]


def test_refused_edit_changes_nothing():
    q = FakeEquationMgr(EQS)
    assert not FeatureOperations._put_equation(q, 0, '"WB" = "NOPE"')
    assert q.t == EQS


def test_missing_global_is_added_back_with_indirect_dependents():
    q = FakeEquationMgr(EQS[1:])
    idx = FeatureOperations._add_missing_global(FeatureOperations, q, "WB", '"WB" = 105')
    assert q.t[idx] == '"WB" = 105' and sorted(q.t) == sorted(['"WB" = 105'] + EQS[1:])


def test_missing_global_untouched_when_another_name_is_missing():
    broken = ['"A" = "X"', '"B" = "Y"']
    q = FakeEquationMgr(broken)
    assert FeatureOperations._add_missing_global(FeatureOperations, q, "X", '"X" = 1') == -1
    assert q.t == broken


@pytest.mark.parametrize("expr", ['"NOPE"*2', '1/)'])
def test_refused_repair_leaves_the_equations_as_they_were(expr):
    q = FakeEquationMgr(EQS[1:])
    assert FeatureOperations._add_missing_global(FeatureOperations, q, "WB", f'"WB" = {expr}') == -1
    assert sorted(q.t) == sorted(EQS[1:])


def test_suppression_values_are_not_undefined_names():
    eq = '"Fillet1" = IIF("WB" > 10, "suppressed", "unsuppressed")'
    assert FeatureOperations._undefined_references([EQS[0], eq]) == {}


@pytest.mark.parametrize("code", [-2147023174, -2147023170, -2147417848, 0x800706BA])
def test_dead_server_is_recognised_by_code_on_localised_windows(code):
    assert is_rpc_disconnect_error(Exception(code, "RPC 服务器不可用。", None, None))
    assert not is_rpc_disconnect_error(Exception(-2147352573, "Member not found.", None, None))


def test_toolbox_database_found_from_the_part_path(tmp_path, monkeypatch):
    monkeypatch.delenv("SW_MCP_TOOLBOX_DIR", raising=False)
    root = tmp_path / "SOLIDWORKS Data [2]"
    (root / "lang" / "english").mkdir(parents=True)
    (root / "lang" / "english" / "swbrowser.sldedb").write_bytes(b"")
    part = root / "browser" / "ISO" / "nuts" / "n.sldprt"
    part.parent.mkdir(parents=True)
    assert ToolboxOperations._toolbox_dir(str(part)) == str(root)


def test_toolbox_env_comes_first(monkeypatch):
    monkeypatch.setenv("SW_MCP_TOOLBOX_DIR", r"D:\TB")
    assert fs_policy.toolbox_data_dirs()[0] == r"D:\TB"


def test_runner_gets_dotnet_root(monkeypatch, tmp_path):
    (tmp_path / "dotnet" / "host" / "fxr").mkdir(parents=True)
    monkeypatch.delenv("DOTNET_ROOT", raising=False)
    monkeypatch.setattr(mecagent_runner, "_dotnet_roots", lambda: [tmp_path / "dotnet"])
    assert mecagent_runner._runner_environment()["DOTNET_ROOT"] == str(tmp_path / "dotnet")


def test_startup_allowance_only_when_solidworks_must_start(monkeypatch):
    cfg = type("C", (), {"startup_timeout": 120})()
    monkeypatch.setattr(server, "find_sldworks_pids", lambda: [42])
    monkeypatch.setattr(server.sw_automation, "_connected", True)
    monkeypatch.setattr(server.sw_automation, "_connected_pid", 42)
    assert server._startup_allowance(cfg) == 0
    monkeypatch.setattr(server.sw_automation, "_connected_pid", 7)
    assert server._startup_allowance(cfg) == 150


@pytest.mark.parametrize("tool", ["extrude_sketch", "cut_extrude", "fillet_edges", "get_simulation_results"])
def test_feature_tools_have_rebuild_time(tool):
    assert server.get_tool_timeout(tool, object(), {}) >= 300


def test_lost_solidworks_is_explained(monkeypatch):
    monkeypatch.setattr(type(server.sw_automation), "is_connected", property(lambda self: False))
    res = server._explain_lost_solidworks("close_document", {"success": False, "error_code": 1,
                                                              "message": "Error: SldWorks.Application.CloseDoc"})
    assert res["error_code"] == int(SwErrors.swConnectionError) and "crashed" in res["message"]
    other = {"success": False, "error_code": 104, "message": "no face there"}
    assert server._explain_lost_solidworks("select", other) is other


def test_caller_errors_of_sustainability_are_not_auto_reported():
    assert SustainabilityError("tool fault").code in issue_reporter.AUTO_REPORT_CODES
    for code in (SwErrors.swInvalidParameter, SwErrors.swNoActiveDocument, SwErrors.swInvalidCall,
                 SwErrors.swInvalidDocumentType):
        assert int(code) not in issue_reporter.AUTO_REPORT_CODES


def test_new_actions_validate():
    v = server.validate_tool_arguments
    assert v("surface", {"kind": "boundary", "profiles": ["a", "b"], "profiles2": ["c"]}) is None
    assert v("face_edit", {"action": "replace", "faces": [{"face": [0, 0, 0]}], "targets": [{"face": [0, 0, 1]}]}) is None
    assert v("drawing_annotate", {"action": "weld_symbol", "edge": [1, 2, 3], "x": 1, "y": 2, "symbol": "fillet",
                                  "size": "a5", "both_sides": True}) is None
