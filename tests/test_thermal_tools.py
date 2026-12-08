"""No-SolidWorks tests for the thermal face-set resolver (MCP-074)."""

from solidworks_mcp.automation.thermal import ThermalOperations


class _Surf:
    def __init__(self, plane=True):
        self.IsPlane = plane


class _Face:
    def __init__(self, normal, box_mm, area_mm2):
        self.Normal = tuple(normal)
        self.GetBox = tuple(v / 1000.0 for v in box_mm)
        self.GetArea = area_mm2 / 1e6
        self.GetSurface = _Surf()
        self._box = box_mm

    def GetClosestPointOn(self, x, y, z):
        lo, hi = self._box[:3], self._box[3:]
        p = [min(max(v * 1000.0, lo[i]), hi[i]) / 1000.0 for i, v in enumerate((x, y, z))]
        return tuple(p) + (0.0, 0.0)


class _Body:
    def __init__(self, name, faces):
        self.Name, self._faces = name, faces

    def GetFaces(self):
        return tuple(self._faces)


def _block(name, z0, z1):
    return _Body(name, [
        _Face((0, 0, -1), (0, 0, z0, 100, 100, z0), 10000),
        _Face((0, 0, 1), (0, 0, z1, 100, 100, z1), 10000),
        _Face((1, 0, 0), (100, 0, z0, 100, 100, z1), 100 * (z1 - z0)),
        _Face((-1, 0, 0), (0, 0, z0, 0, 100, z1), 100 * (z1 - z0)),
    ])


class _Doc:
    def __init__(self, bodies):
        self.bodies = bodies

    def GetBodies2(self, kind, visible):
        return ((self.bodies[0],), (self.bodies[1],))  # nested, as seen under the server's STA worker


class _Ops(ThermalOperations):
    pass


def _doc():
    return _Doc([_block("Foam", 0, 50), _block("Steel", 50, 52)])


def test_normal_spec_selects_outward_faces_and_reports_area():
    faces, summary, err = _Ops()._resolve_face_specs(_doc(), [{"body": "Foam", "normal": "-Z"}])
    assert err is None and summary["face_count"] == 1 and summary["area_mm2"] == 10000


def test_at_and_within_filters():
    _, s, err = _Ops()._resolve_face_specs(_doc(), [{"body": "*", "normal": "+X", "at": 100}])
    assert err is None and s["face_count"] == 2 and s["area_mm2"] == 5200
    _, s, err = _Ops()._resolve_face_specs(_doc(), [{"body": "*", "normal": "+X", "within": {"z": [0, 30]}}])
    assert err is None and s["face_count"] == 1


def test_point_on_shared_face_needs_body():
    _, _, err = _Ops()._resolve_face_specs(_doc(), [{"point": [50, 50, 50]}])
    assert err and "several bodies" in err
    _, s, err = _Ops()._resolve_face_specs(_doc(), [{"point": [50, 50, 50], "body": "Steel"}])
    assert err is None and s["face_count"] == 1


def test_unknown_body_and_no_match_fail():
    _, _, err = _Ops()._resolve_face_specs(_doc(), [{"body": "Glass", "all": True}])
    assert err and "no body" in err
    _, _, err = _Ops()._resolve_face_specs(_doc(), [{"body": "Foam", "normal": "+Y"}])
    assert err and "matched no face" in err


class _Feat:
    def __init__(self, name):
        self.Name = name


class _HistBody:
    def __init__(self, name, feats):
        self.Name, self._feats = name, [_Feat(f) for f in feats]

    def GetFeatures(self):
        return tuple(self._feats)


def test_match_bodies_falls_back_to_feature_history():
    a = _HistBody("Split Line1[1]", ["Boss-Extrude1", "Split Line1"])
    b = _HistBody("Split Line1[2]", ["Boss-Extrude2", "Split Line1"])
    got, err = ThermalOperations._match_bodies([a, b], "Boss-Extrude1")
    assert err is None and got == [a]
    got, err = ThermalOperations._match_bodies([a, b], "Cut-Extrude9")
    assert got == [] and "no body named" in err


def test_part_body_names_for_feature():
    class _Doc:
        def GetBodies2(self, *_):
            return (_HistBody("Split Line1[1]", ["Boss-Extrude1"]), _HistBody("Split Line1[2]", ["Boss-Extrude2"]))
    assert ThermalOperations._part_body_names_for_feature(_Doc(), "boss-extrude2") == ["Split Line1[2]"]
