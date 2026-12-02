"""No-SolidWorks test: inspect_model resolves lightweight components first (MCP-072)."""

from solidworks_mcp.automation.inspection import InspectionOperations


class _Comp:
    def __init__(self, state):
        self.state = state

    def GetSuppression2(self):
        return self.state


class _Doc:
    def __init__(self, states):
        self.comps = [_Comp(s) for s in states]
        self.resolved = False

    def GetComponents(self, top_only):
        return self.comps

    def ResolveAllLightWeightComponents(self, warn):
        self.resolved = True
        return 1


def test_resolves_only_when_lightweight_present():
    doc = _Doc([2, 1, 1, 0])
    assert InspectionOperations._resolve_lightweight(doc) == 2 and doc.resolved
    doc = _Doc([2, 3, 0])
    assert InspectionOperations._resolve_lightweight(doc) == 0 and not doc.resolved
