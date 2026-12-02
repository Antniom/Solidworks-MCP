"""No-SolidWorks tests for the explode_assembly tool (MCP-068)."""

from solidworks_mcp.automation.assemblies import AssemblyOperations
from solidworks_mcp.constants import SwDocumentTypes


class _Comp:
    def __init__(self, name, doc):
        self.Name2, self.doc = name, doc

    def Select2(self, append, mark):
        if not append:
            self.doc.selected = []
        self.doc.selected.append(self)
        return True


class _Step:
    def __init__(self, name, comps, dist_m, vec):
        self.Name, self.comps, self.ExplodeDistance, self.vec = name, comps, dist_m, vec

    def GetNumOfComponents(self):
        return len(self.comps)

    def GetComponentName(self, i):
        return self.comps[i].Name2

    def GetComponentXform(self):
        return [1, 0, 0, 0, 1, 0, 0, 0, 1] + [v * self.ExplodeDistance for v in self.vec] + [1, 0, 0, 0]


class _Cfg:
    Name = "Exploded"

    def __init__(self, doc, swap_axes=False):
        self.doc, self.steps, self.swap_axes = doc, [], swap_axes

    def GetNumberOfExplodeSteps(self):
        return len(self.steps)

    def GetExplodeStep(self, i):
        return self.steps[i]

    def AddExplodeStep2(self, dist, axis, reverse, ang, rot_axis, rev_ang, about_origin, autospace, err):
        if not self.doc.selected:
            return (None, 1)
        if self.swap_axes:
            axis = (axis + 1) % 3
        vec = [0.0, 0.0, 0.0]
        vec[axis] = -1.0 if reverse else 1.0
        st = _Step(f"Explode Step{len(self.steps) + 1}", list(self.doc.selected), dist, vec)
        self.steps.append(st)
        return (st, 0)

    def DeleteExplodeStep(self, name):
        before = len(self.steps)
        self.steps = [s for s in self.steps if s.Name != name]
        return len(self.steps) < before


class _CfgMgr:
    def __init__(self, cfg):
        self.ActiveConfiguration = cfg


class _Doc:
    def __init__(self, names, swap_axes=False):
        self.selected, self.views, self.shown = [], [], None
        self.comps = [_Comp(n, self) for n in names]
        self.ConfigurationManager = _CfgMgr(_Cfg(self, swap_axes))

    def GetType(self):
        return SwDocumentTypes.swDocASSEMBLY

    def GetComponents(self, top_only):
        return self.comps

    def GetExplodedViewNames2(self, cfg):
        return tuple(self.views)

    def CreateExplodedView(self):
        self.views.append("ExplView1")
        cfg = self.ConfigurationManager.ActiveConfiguration
        cfg.steps.append(_Step("Chain1", list(self.comps), 0.0, [0.0, 0.0, 0.0]))  # SolidWorks' placeholder

    def ClearSelection2(self, all_):
        self.selected = []

    def ShowExploded2(self, show, name):
        self.shown = (show, name)
        return True

    def GraphicsRedraw2(self):
        pass


class _Ops:
    explode_assembly = AssemblyOperations.explode_assembly
    _parse_explode_direction = staticmethod(AssemblyOperations._parse_explode_direction)
    _match_components = staticmethod(AssemblyOperations._match_components)
    _step_translation_mm = staticmethod(AssemblyOperations._step_translation_mm)

    def __init__(self, doc):
        self.doc = doc

    def get_active_doc(self):
        return self.doc, None

    def _result(self, ok, message, code=None, data=None):
        return {"success": ok, "message": message, "data": data}


def test_add_steps_creates_view_selects_and_reports_translation():
    doc = _Doc(["DOR-000-1", "DRW-000-1/Handle-1", "TOP-000-1"])
    res = _Ops(doc).explode_assembly(steps=[
        {"components": ["DOR-000-1"], "direction": "+Z", "distance": 600},
        {"components": ["Handle-1", "TOP-000-1"], "direction": "-y", "distance": 50},
    ])
    assert res["success"], res
    steps = res["data"]["steps"]
    assert steps[0]["translation_mm"] == [0.0, 0.0, 600.0]
    assert steps[1]["translation_mm"] == [0.0, -50.0, 0.0]
    assert steps[1]["components"] == ["DRW-000-1/Handle-1", "TOP-000-1"]
    assert doc.views == ["ExplView1"] and doc.shown == (True, "ExplView1")
    assert res["data"]["total_steps"] == 2  # placeholder Chain1 removed


def test_missing_component_fails_before_touching_model():
    doc = _Doc(["DOR-000-1"])
    res = _Ops(doc).explode_assembly(steps=[{"components": ["Nope-1"], "direction": "+X", "distance": 10}])
    assert not res["success"] and "Nope-1" in res["message"]
    assert doc.views == [] and doc.ConfigurationManager.ActiveConfiguration.steps == []


def test_bad_direction_or_distance_rejected():
    doc = _Doc(["A-1"])
    for bad in ({"components": ["A-1"], "direction": "up", "distance": 10},
                {"components": ["A-1"], "direction": "+X", "distance": 0}):
        assert not _Ops(doc).explode_assembly(steps=[bad])["success"]


def test_axis_mismatch_is_flagged():
    doc = _Doc(["A-1"], swap_axes=True)
    res = _Ops(doc).explode_assembly(steps=[{"components": ["A-1"], "direction": "+X", "distance": 10}])
    assert not res["success"]
    assert "warning" in res["data"]["steps"][0]


def test_list_show_collapse_delete():
    doc = _Doc(["A-1", "B-1"])
    ops = _Ops(doc)
    ops.explode_assembly(steps=[{"components": ["A-1"], "direction": "+X", "distance": 10},
                                {"components": ["B-1"], "direction": "-X", "distance": 20}])
    lst = ops.explode_assembly(action="list")["data"]
    assert lst["views"] == ["ExplView1"] and [s["distance_mm"] for s in lst["steps"]] == [10.0, 20.0]
    assert ops.explode_assembly(action="collapse")["success"] and doc.shown == (False, "ExplView1")
    res = ops.explode_assembly(action="delete_steps", step_names=["Explode Step1"])
    assert res["success"] and res["data"]["remaining"] == ["Explode Step2"]
    assert not ops.explode_assembly(action="delete_steps", step_names=["Ghost"])["success"]
    assert ops.explode_assembly(action="delete_steps")["data"]["remaining"] == []


def test_show_without_view_fails():
    assert not _Ops(_Doc(["A-1"])).explode_assembly(action="show")["success"]
