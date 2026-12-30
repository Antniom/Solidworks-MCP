"""Regression tests for the Firestore reports of 24-30 December 2026 (offline)."""
from unittest.mock import MagicMock

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation.assemblies import AssemblyOperations
from solidworks_mcp.constants import SwDocumentTypes
from solidworks_mcp.core.com_compat import set_feature_colour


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
    sw = server.sw_automation
    monkeypatch.setattr(sw, "_remembered_picks", None, raising=False)
    monkeypatch.setattr(sw, "remember_selection", lambda: setattr(sw, "_remembered_picks", ("a", ["f"])))
    ok = {"success": True, "message": "", "data": None}
    seen = []
    for tool in ("select", "list_components", "add_component"):
        monkeypatch.setitem(server._TOOL_HANDLERS, tool, lambda a: dict(ok))
        server._dispatch(tool, {})
        seen.append(bool(sw._remembered_picks))
    assert seen == [True, True, False]


class Face:
    def __init__(self, owner):
        self.owner, self.MaterialPropertyValues = owner, None

    def GetFeature(self):
        return self.owner

    def SetMaterialPropertyValues2(self, arr, _scope, _names):
        self.MaterialPropertyValues = list(getattr(arr, "value", arr))

    def GetMaterialPropertyValues2(self, _scope, _names):
        return self.MaterialPropertyValues


class Feature:
    def __init__(self, name):
        self.Name, self.faces, self.colour = name, [], "old"

    def GetFaces(self):
        return self.faces

    def RemoveMaterialProperty2(self, _scope, _names):
        self.colour = None

    def SetMaterialPropertyValues2(self, _arr, _scope, _names):
        self.colour = "set"


def test_feature_colour_goes_on_its_own_faces_only():
    hole, plate = Feature("Hole"), Feature("Plate")
    mine, other = Face(hole), Face(plate)
    hole.faces = [mine, other]
    assert set_feature_colour(hole, [0, 0.4, 0, 0.5, 0.6, 0.4, 0.3, 0, 0]) == 1
    assert mine.MaterialPropertyValues[:3] == [0, 0.4, 0]
    assert other.MaterialPropertyValues is None and hole.colour is None


def test_feature_without_faces_is_coloured_itself():
    plane = Feature("Plane1")
    assert set_feature_colour(plane, [1, 0, 0, 1, 1, 0, 0, 0, 0]) == 0
    assert plane.colour == "set"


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
