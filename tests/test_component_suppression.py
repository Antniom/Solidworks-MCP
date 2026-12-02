"""No-SolidWorks tests for component suppression in assemblies (MCP-063)."""

from solidworks_mcp.automation.features import FeatureOperations


class _Comp:
    def __init__(self, name, state=2):
        self.Name2, self.state = name, state

    def SetSuppression2(self, state):
        self.state = state
        return 1

    @property
    def GetSuppression2(self):  # late-bound COM may expose it as a property
        return self.state


class _Doc:
    def __init__(self, comps):
        self.comps = comps

    def GetComponents(self, top_only):
        return self.comps

    def EditRebuild3(self):
        return True


class _Ops:
    _set_component_suppression = FeatureOperations._set_component_suppression

    def _result(self, ok, message, code=None, data=None):
        return {"success": ok, "message": message, "data": data}


def test_suppresses_nested_component_by_full_path_and_by_short_name():
    cap = _Comp("Drive-1/Cap-1")
    doc = _Doc([_Comp("Drive-1"), cap])
    res = _Ops()._set_component_suppression(doc, "Drive-1/Cap-1", True)
    assert res["success"] and cap.state == 0
    res = _Ops()._set_component_suppression(doc, "cap-1", False)
    assert res["success"] and cap.state == 2


def test_exact_path_wins_over_short_name():
    top = _Comp("Cap-1")
    nested = _Comp("Drive-1/Cap-1")
    _Ops()._set_component_suppression(_Doc([nested, top]), "Cap-1", True)
    assert top.state == 0 and nested.state == 2


def test_no_component_returns_none_so_features_are_tried():
    assert _Ops()._set_component_suppression(_Doc([_Comp("A-1")]), "Boss-Extrude1", True) is None


def test_reports_failure_when_state_does_not_change():
    class _Stuck(_Comp):
        def SetSuppression2(self, state):
            return 0

    res = _Ops()._set_component_suppression(_Doc([_Stuck("A-1")]), "A-1", True)
    assert res["success"] is False and "not suppressed" in res["message"]
