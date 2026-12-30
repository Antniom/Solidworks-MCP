"""Regression tests for the Firestore reports of 24-30 December 2026 (offline)."""
from unittest.mock import MagicMock

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation.assemblies import AssemblyOperations
from solidworks_mcp.constants import SwDocumentTypes


class Selection:
    """ISelectionMgr that can be emptied behind the server's back."""

    def __init__(self, *items):
        self.items = list(items)

    def GetSelectedObjectCount2(self, _mark):
        return len(self.items)

    def GetSelectedObject6(self, i, _mark):
        return self.items[i - 1]


@pytest.fixture
def assembly():
    ops = AssemblyOperations.__new__(AssemblyOperations)
    doc = MagicMock()
    doc.SelectionManager = Selection("face A", "face B")
    ops._sw_app = MagicMock(ActiveDoc=doc)
    ops._get_doc_title = lambda d: "Mold.SLDASM"
    return ops, doc


def test_picks_survive_a_selection_dropped_by_solidworks(assembly):
    ops, doc = assembly
    ops.remember_selection()
    doc.SelectionManager.items.clear()
    assert ops.recall_selection(doc) == ["face A", "face B"]


def test_picks_are_not_used_in_another_document(assembly):
    ops, doc = assembly
    ops.remember_selection()
    ops._get_doc_title = lambda d: "Other.SLDASM"
    assert ops.recall_selection(doc) == []


def test_picks_are_dropped_after_a_tool_that_can_change_the_model(monkeypatch):
    calls = []
    monkeypatch.setattr(server.sw_automation, "remember_selection", lambda: calls.append("remember"))
    monkeypatch.setattr(server.sw_automation, "forget_selection", lambda: calls.append("forget"))
    ok = {"success": True, "message": "", "data": None}
    for tool in ("select", "list_components", "add_component"):
        monkeypatch.setitem(server._TOOL_HANDLERS, tool, lambda a: dict(ok))
        server._dispatch(tool, {})
    assert calls == ["remember", "forget"]


@pytest.mark.parametrize("ext,kind", [(".PRTDOT", SwDocumentTypes.swDocPART), (".ASMDOT", SwDocumentTypes.swDocASSEMBLY),
                                      (".DRWDOT", SwDocumentTypes.swDocDRAWING)])
def test_templates_open_as_their_own_document_type(monkeypatch, tmp_path, ext, kind):
    from solidworks_mcp.automation import documents
    path = tmp_path / f"A3{ext}"
    path.write_bytes(b"x")
    asked = []
    monkeypatch.setattr(type(server.sw_automation), "is_connected", property(lambda self: True))
    monkeypatch.setattr("solidworks_mcp.core.get_fs_policy",
                        lambda: MagicMock(validate_path=lambda p, must_exist: (True, str(path), "")))
    monkeypatch.setattr(documents, "open_doc6", lambda app, p, t, o: asked.append(t) or (None, 2, 0))
    server.sw_automation.open_document(str(path))
    assert asked == [int(kind)]
