"""
No-SolidWorks tests for the fixes and tools added from the live-use reports: feature tree dedupe,
sketch entity picking, flat-pattern DXF extent, add-in lookup, project context search and schemas.
"""

import pytest

from solidworks_mcp import server
from solidworks_mcp.automation import diagnostics, reference_geometry, sketch_constraints
from solidworks_mcp.ui import project


def _tree(features, sketches):
    return {"success": True, "data": {"featureTree": {"features": features, "sketches": sketches}}}


def test_absorbed_sketch_listed_once_under_its_parent():
    res = server._dedupe_feature_tree(_tree(
        [{"name": "Origin", "id": 1, "parent_name": None},
         {"name": "Sketch1", "id": 43, "parent_name": None},
         {"name": "Boss-Extrude1", "id": 44, "parent_name": None},
         {"name": "Sketch1", "id": 43, "parent_name": "Boss-Extrude1"}],
        [{"feature_name": "Sketch1"}, {"feature_name": "Sketch1"}]))
    tree = res["data"]["featureTree"]
    assert [(f["name"], f["parent_name"]) for f in tree["features"]] == [
        ("Origin", None), ("Boss-Extrude1", None), ("Sketch1", "Boss-Extrude1")]
    assert tree["sketches"] == [{"feature_name": "Sketch1"}]


def test_dedupe_leaves_failures_and_odd_shapes_alone():
    fail = {"success": False, "message": "x", "data": None}
    assert server._dedupe_feature_tree(fail) is fail
    odd = {"success": True, "data": {"featureTree": "not a dict"}}
    assert server._dedupe_feature_tree(odd) == odd


class _P:
    def __init__(self, x, y):
        self.X, self.Y = x, y


class _Line:
    def __init__(self, a, b):
        self.a, self.b = _P(*a), _P(*b)

    def GetType(self):
        return 0

    def GetStartPoint2(self):
        return self.a

    def GetEndPoint2(self):
        return self.b


class _Circle:
    def __init__(self, c, r):
        self.c, self.r = _P(*c), r

    def GetType(self):
        return 1

    def GetCenterPoint2(self):
        return self.c

    def GetRadius(self):
        return self.r


def test_segment_distance_line_and_circle():
    line = _Line((0, 0), (0.1, 0))
    assert sketch_constraints._seg_distance(line, (0.05, 0.0002)) == pytest.approx(0.0002)
    assert sketch_constraints._seg_distance(line, (0.12, 0)) == pytest.approx(0.02)  # past the end point
    circ = _Circle((0.05, 0.025), 0.01)
    assert sketch_constraints._seg_distance(circ, (0.06, 0.025)) == pytest.approx(0.0)
    assert sketch_constraints._seg_distance(circ, (0.05, 0.025)) == pytest.approx(0.01)


def test_dxf_extent_reads_header(tmp_path):
    f = tmp_path / "flat.dxf"
    f.write_text("0\nSECTION\n2\nHEADER\n9\n$EXTMIN\n10\n-1.5\n20\n2.0\n30\n0.0\n"
                 "9\n$EXTMAX\n10\n98.5\n20\n85.712\n30\n0.0\n0\nENDSEC\n", encoding="utf-8")
    assert reference_geometry.ReferenceGeometryOperations._dxf_extent(str(f)) == {
        "flat_width_mm": 100.0, "flat_height_mm": 83.712, "extent_source": "header"}


def test_dxf_extent_measures_geometry_not_text(tmp_path):
    # A stale header and the Educational-edition watermark (MTEXT below the part) must not count.
    f = tmp_path / "flat.dxf"
    f.write_text(chr(10).join(['0', 'SECTION', '2', 'HEADER', '9', '$EXTMIN', '10', '0', '20', '0', '9', '$EXTMAX', '10', '338', '20', '500', '0', 'ENDSEC', '0', 'SECTION', '2', 'ENTITIES', '0', 'LINE', '8', '0', '10', '0.0', '20', '0.0', '11', '100.0', '21', '0.0', '0', 'LINE', '8', '0', '10', '100.0', '20', '0.0', '11', '100.0', '21', '60.0', '0', 'ARC', '8', '0', '10', '50.0', '20', '60.0', '40', '5.0', '0', 'MTEXT', '8', '0', '10', '0.0', '20', '-8.27', '1', 'For Instructional Use Only.', '0', 'ENDSEC', '0', 'EOF']), encoding="utf-8")
    assert reference_geometry.ReferenceGeometryOperations._dxf_extent(str(f)) == {
        "flat_width_mm": 100.0, "flat_height_mm": 65.0, "extent_source": "entities"}


def test_addin_lookup_by_title_and_alias(monkeypatch):
    regs = [{"title": "SOLIDWORKS Visualize", "clsid": "{A}", "dll": "v.dll", "description": ""},
            {"title": "SolidWorks Flow Simulation 2025", "clsid": "{B}", "dll": "f.dll", "description": ""},
            {"title": "SOLIDWORKS Plastics", "clsid": "{C}", "dll": "p.dll", "description": ""}]
    monkeypatch.setattr("solidworks_mcp.core.capabilities.discover_registered_addins", lambda: regs)
    assert diagnostics._match_registered_addin("visualize")[0]["clsid"] == "{A}"
    assert diagnostics._match_registered_addin("CFD")[0]["clsid"] == "{B}"
    hit, hint = diagnostics._match_registered_addin("nonexistent")
    assert hit is None and "SOLIDWORKS Plastics" in hint
    assert "photoview" in diagnostics.RETIRED_ADDINS and "photoview" not in diagnostics.KNOWN_ADDINS


def test_context_file_found_in_any_subfolder_but_not_a_stray_claude_md(tmp_path, monkeypatch):
    from solidworks_mcp.core import fs_policy
    monkeypatch.setattr(fs_policy, "_GLOBAL_FS_POLICY", fs_policy.FileSystemPolicy(allowed_roots=[str(tmp_path)]))
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "CLAUDE.md").write_text("# repo notes", encoding="utf-8")
    assert project.find_context_file(str(tmp_path)) is None
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "AGENT_CONTEXT.md").write_text("# ctx", encoding="utf-8")
    assert project.find_context_file(str(tmp_path)).endswith("AGENT_CONTEXT.md")


@pytest.mark.parametrize("tool,args", [
    ("sketch_constrain", {"action": "relation", "relation": "coincident", "entities": [{"point": [0, 0]}, {"origin": True}]}),
    ("sketch_constrain", {"action": "dimension", "kind": "diameter", "entities": [{"segment": [10, 0]}], "value": 12}),
    ("sketch_constrain", {"action": "fully_define"}),
    ("create_reference_plane", {"mode": "angle", "references": [{"plane": "Top"}, {"edge": [50, 0, 0]}], "angle": 30}),
    ("measure_entities", {"entities": [{"face": [0, 1, 2]}, {"feature": "Axis1"}]}),
    ("export_flat_pattern_dxf", {"filepath": "C:/x/flat.dxf"}),
    ("add_drawing_view", {"parent_view": "Drawing View1", "x": 250, "y": 120}),
    ("create_drawing_from_model", {"x": 100, "y": 120, "unit": "mm"}),
    ("create_hole_wizard", {"size": "M6", "point": [45, 25, 20]}),
    ("create_sketch", {"plane_name": "Plane1"}),
])
def test_new_arguments_pass_schema(tool, args):
    assert server._validate_tool_arguments(tool, args) is None


@pytest.mark.parametrize("tool,args", [
    ("sketch_constrain", {"action": "relation", "relation": "glue", "entities": [{"point": [0, 0]}]}),
    ("sketch_constrain", {"action": "relation", "relation": "fix", "entities": [{"point": [0, 0], "segment": [1, 1]}]}),
    ("sketch_draw", {"shape": "hexagon"}),
    ("add_sketch_relation", {"relation": "fix", "entities": [{"point": [0, 0]}]}),  # merged: a hint, not a call
    ("create_reference_plane", {"references": [{"face": [0, 1]}]}),
    ("measure_entities", {"entities": [{"plane": "Top"}, {"plane": "Front"}, {"plane": "Right"}]}),
])
def test_bad_arguments_rejected_by_schema(tool, args):
    assert server._validate_tool_arguments(tool, args)


def test_relative_and_home_paths_go_to_the_output_folder(tmp_path, monkeypatch):
    from solidworks_mcp.core import fs_policy
    monkeypatch.setattr(fs_policy, "default_output_dir", lambda sub="": str(tmp_path / sub) if sub else str(tmp_path))
    pol = fs_policy.FileSystemPolicy(allowed_roots=[str(tmp_path)])
    ok, canonical, _ = pol.validate_path("part.SLDPRT")
    assert ok and canonical.lower() == str(tmp_path / "part.SLDPRT").lower()
    assert not pol.normalize("~/x.png").startswith("~")


def test_open_document_folders_are_allowed(tmp_path):
    from solidworks_mcp.core import fs_policy
    proj = tmp_path / "proj"
    proj.mkdir()
    pol = fs_policy.FileSystemPolicy(allowed_roots=[])
    pol.allowed_roots = []  # nothing allowed by default for this test
    assert not pol.is_path_allowed(str(proj / "a.SLDPRT"))
    pol.dynamic_roots_provider = lambda: [str(proj)]
    assert pol.is_path_allowed(str(proj / "a.SLDPRT"))
    ok, _, msg = fs_policy.FileSystemPolicy(allowed_roots=[]).validate_path(r"Z:\nowhere\a.SLDPRT")
    assert not ok and "SW_MCP_ALLOWED_DIRS" in msg


class _Feat:
    def __init__(self, name, typ):
        self.Name, self._t, self.GetNextFeature = name, typ, None

    def GetTypeName2(self):
        return self._t


class _Doc:
    def __init__(self, names):
        feats = [_Feat("Commenti", "CommentsFolder")] + [_Feat(n, "RefPlane") for n in names] + [_Feat("Origine", "OriginProfileFeature")]
        for a, b in zip(feats, feats[1:]):
            a.GetNextFeature = b
        self.FirstFeature = feats[0]
        self._by = {f.Name: f for f in feats}

    def FeatureByName(self, n):
        return self._by.get(n)


def test_standard_planes_resolve_in_localised_solidworks():
    from solidworks_mcp.core.selection import standard_plane_name
    ita = _Doc(["Piano frontale", "Piano superiore", "Piano destro"])
    assert [standard_plane_name(ita, p) for p in ("Front Plane", "Top Plane", "Right Plane")] == [
        "Piano frontale", "Piano superiore", "Piano destro"]
    eng = _Doc(["Front Plane", "Top Plane", "Right Plane"])
    assert standard_plane_name(eng, "Top Plane") == "Top Plane"
    assert standard_plane_name(ita, "Plane1") == "Plane1"


def test_environment_failures_are_not_auto_reported():
    from solidworks_mcp.core import issue_reporter
    assert not issue_reporter.maybe_auto_report(
        "save_document", {}, "Filesystem security violation: Access denied: ...", 4, "x")
    from solidworks_mcp.constants import SwErrors
    assert int(SwErrors.swSolidWorksNotFound) not in issue_reporter.AUTO_REPORT_CODES


def test_auto_constrain_runs_only_before_sketch_consuming_tools(monkeypatch):
    calls = []
    monkeypatch.setattr(server, "_auto_constrain_active_sketch",
                        lambda: calls.append(1) or {"fully_defined": True, "dimensions_added": 3})
    res = server._with_auto_constrain("extrude_sketch", lambda: {"success": True, "message": "Extruded", "data": {}})
    assert calls and res["message"].endswith("sketch fully defined (+3 dimensions)")
    assert res["data"]["sketch_constraints"]["fully_defined"]
    calls.clear()
    res = server._with_auto_constrain("fillet_edges", lambda: {"success": True, "message": "Fillet", "data": {}})
    assert not calls and res["message"] == "Fillet"


def test_auto_constrain_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("SW_MCP_AUTO_CONSTRAIN", "0")
    assert server._auto_constrain_active_sketch() is None
    assert server._validate_tool_arguments("create_sketch", {"plane": "Front", "constrain": False}) is None


def test_drawing_unit_is_not_auto_filled():
    from solidworks_mcp.tool_schemas import length_unit_arguments
    assert "unit" not in length_unit_arguments("create_drawing_from_model")  # x/y stay metres by default
    assert "unit" in length_unit_arguments("add_drawing_view")


def test_runner_reports_missing_dotnet_runtime(tmp_path, monkeypatch):
    from solidworks_mcp.core import mecagent_runner as m
    exe = tmp_path / "MecAgent.SolidWorks.Runner.exe"
    exe.write_bytes(b"")
    (tmp_path / "MecAgent.SolidWorks.Runner.runtimeconfig.json").write_text(
        '{"runtimeOptions": {"frameworks": [{"name": "Microsoft.NETCore.App", "version": "10.0.0"}]}}',
        encoding="utf-8")
    monkeypatch.setattr(m, "_dotnet_roots", lambda: [tmp_path / "no-dotnet"])
    msg = m.missing_dotnet_frameworks(str(exe))
    assert msg and ".NET 10" in msg and "detail='list'" in msg
    shared = tmp_path / "dn" / "shared" / "Microsoft.NETCore.App" / "10.0.9"
    shared.mkdir(parents=True)
    monkeypatch.setattr(m, "_dotnet_roots", lambda: [tmp_path / "dn"])
    assert m.missing_dotnet_frameworks(str(exe)) is None


def test_motion_addin_maps_to_cmotionsw():
    rels = diagnostics.KNOWN_ADDINS["motion"]
    assert rels[0] == "cmotionsw.dll"


def test_save_error_bits_are_named():
    from solidworks_mcp.automation.documents import DocumentOperations as D
    assert "swReadOnlySaveError" in D._save_error_text(2) and "swFileLockError" in D._save_error_text(16)
    from solidworks_mcp.constants import SwErrors
    assert D._import_error_code("The file contains only wireframe curves") == int(SwErrors.swInvalidFileType)
    assert D._import_error_code("translator failed") == int(SwErrors.swFileLoadError)


def test_assembly_open_gets_a_longer_timeout():
    from solidworks_mcp.config import get_config
    cfg = get_config()
    assert server.get_tool_timeout("open_document", cfg, {"filepath": "C:/x/top.SLDASM"}) >= 300
    assert server.get_tool_timeout("open_document", cfg, {"filepath": "C:/x/p.SLDPRT"}) <= 120


def test_new_tool_schemas_accept_scale_body():
    assert server._validate_tool_arguments("scale_body", {"scale": 1.015}) is None
    assert server._validate_tool_arguments("scale_body", {"scale": 0}) is not None


def test_sketch_tool_schemas():
    v = server._validate_tool_arguments
    assert v("sketch_draw", {"shape": "slot", "start": [0, 0, 0], "end": [40, 0, 0], "width": 10}) is None
    assert v("sketch_draw", {"shape": "ellipse", "radius": 15, "minor_radius": 8}) is None
    assert v("sketch_draw", {"shape": "spline", "world_points": [[0, 0, 0], [1, 2, 0]], "closed": False}) is None
    assert v("sketch_edit", {"action": "fillet", "entities": [{"point": [0, 0]}], "radius": 5}) is None
    assert v("sketch_edit", {"action": "bogus"}) is not None
    assert v("create_sketch", {"plane": "3d"}) is None


def test_sketch_draw_shape_argument_rules():
    r = server._sketch_draw({"shape": "slot", "start": [0, 0, 0], "end": [1, 0, 0]})
    assert not r["success"] and "width" in r["message"]
    r = server._sketch_draw({"shape": "ellipse", "radius": 5, "minor_radius": 2, "sides": 6})
    assert not r["success"] and "sides" in r["message"]


def test_feature3d_tool_schemas():
    v = server._validate_tool_arguments
    assert v("loft", {"profiles": ["Sketch1", "Sketch2"], "cut": True}) is None
    assert v("loft", {"profiles": ["Sketch1"]}) is not None
    assert v("sweep", {"profile": "Sketch1", "path": "3DSketch1"}) is None
    assert v("rib", {"sketch": "Sketch3", "thickness": 2}) is None
    assert v("draft", {"neutral": {"plane": "Top"}, "faces": [{"face": [0, 0, 0]}], "angle": 3}) is None
    assert v("cosmetic_thread", {"edge": [4, 60, 0], "diameter": 10, "depth": 12}) is None
    assert v("reference_geometry", {"kind": "axis", "references": [{"plane": "Front"}, {"plane": "Right"}]}) is None
    assert v("body_edit", {"action": "split", "tool": {"plane": "Front"}}) is None
    assert v("curve", {"kind": "helix", "sketch": "Sketch6", "height": 30, "pitch": 5}) is None
    assert v("wrap", {"sketch": "Sketch7", "face": {"face": [0, 30, 20]}, "type": "deboss"}) is None
    assert v("face_edit", {"action": "translate", "faces": [{"face": [0, 0, 0]}], "translate": [0, 3, 0]}) is None
    assert v("face_edit", {"action": "bogus", "faces": [{"face": [0, 0, 0]}]}) is not None


def test_surface_tool_schema():
    v = server._validate_tool_arguments
    assert v("surface", {"kind": "extrude", "sketch": "Sketch1", "depth": 20}) is None
    assert v("surface", {"kind": "knit", "faces": [{"face": [0, 0, 0]}, {"face": [1, 1, 1]}], "form_solid": True}) is None
    assert v("surface", {"kind": "trim", "sketch": "Sketch3", "faces": [{"face": [15, 60, 5]}], "remove": [[15, 60, 5]]}) is None
    assert v("surface", {"kind": "bogus"}) is not None


def test_fabrication_tool_schemas():
    v = server._validate_tool_arguments
    assert v("sheet_metal_edit", {"action": "hem", "edges": [{"edge": [70, 2, 60]}], "length": 8}) is None
    assert v("sheet_metal_edit", {"action": "flatten"}) is None
    assert v("weldment", {"action": "structural_member", "sketch": "Sketch1", "type": "square tube", "size": "40 x 40 x 4"}) is None
    assert v("weldment", {"action": "cut_list"}) is None
    assert v("mold", {"action": "tooling_split", "sketch": "Sketch2", "distance": 30, "distance2": 15}) is None
    assert v("mold", {"action": "core"}) is not None


def test_evaluate_and_assembly_tool_schemas():
    v = server._validate_tool_arguments
    assert v("evaluate", {"action": "thickness_analysis", "min_thickness": 2}) is None
    assert v("evaluate", {"action": "section_properties", "faces": [{"face": [30, 0, 20]}]}) is None
    assert v("assembly_edit", {"action": "linear_pattern", "components": ["peg-1"], "direction": {"edge": [100, 10, 0]},
                               "count": 4, "spacing": 40}) is None
    assert v("assembly_edit", {"action": "replace", "components": ["peg-1"], "new_path": "C:/x/post.SLDPRT"}) is None
    assert v("advanced_mate", {"type": "width", "width": [{"face": [0, 5, 50]}, {"face": [200, 5, 50]}],
                               "tab": [{"face": [94, 25, 50]}, {"face": [106, 25, 50]}]}) is None
    assert v("advanced_mate", {"type": "cam"}) is not None  # left out: it crashed SolidWorks


def test_drawing_fea_motion_tool_schemas():
    v = server._validate_tool_arguments
    assert v("drawing_annotate", {"action": "hole_table", "edge": [0, 0, 10], "points": [[50, 15, 10]], "x": 20, "y": 280}) is None
    assert v("drawing_annotate", {"action": "gtol", "symbol": "position", "tolerance": "0.1", "datums": ["A"], "x": 60, "y": 200}) is None
    assert v("fea_setup", {"action": "gravity", "direction": [0, -1, 0]}) is None
    assert v("fea_setup", {"action": "frequencies", "study_name": "F1"}) is None
    assert v("motion_study", {"action": "add_motor", "location": {"face": [55, 25, 50]}, "speed": 60}) is None
    assert v("motion_study", {"action": "results"}) is not None
    assert v("motion_study", {"action": "add_spring"}) is not None
    assert v("capture_viewport", {"section_plane": "Right", "section_offset": 25}) is None


def test_component_lookup_prefers_exact_and_unique_leaf():
    """MCP-086: a bare name must not resolve to a same-named part nested in a subassembly."""
    from types import SimpleNamespace
    from solidworks_mcp.automation.assembly_tools import AssemblyToolOperations as AssemblyToolsMixin

    comps = [SimpleNamespace(Name2="A-1/Box-1"), SimpleNamespace(Name2="Box-1"), SimpleNamespace(Name2="B-1/Pin-1"),
             SimpleNamespace(Name2="C-1/Pin-1"), SimpleNamespace(Name2="C-1/Nut-1")]
    doc = SimpleNamespace(GetComponents=lambda top: comps)
    m = AssemblyToolsMixin.__new__(AssemblyToolsMixin)
    assert m._component(doc, "Box-1") is comps[1]
    assert m._component(doc, "A-1/Box-1") is comps[0]
    assert m._component(doc, "Pin-1") is None
    assert m._component(doc, "Nut-1") is comps[4]


def test_dismiss_dialog_falls_back_to_idok_for_captionless_buttons(monkeypatch):
    """MCP-087: the SolidWorks Modify box has icon buttons with no caption; 'ok' must still close it."""
    from solidworks_mcp.utils import dialog_manager as dm

    state = {"open": True, "posted": []}

    class FakeUser32:
        def IsWindow(self, h):
            return state["open"]

        def PostMessageW(self, h, msg, wparam, lparam):
            state["posted"].append((msg, wparam))
            if msg == dm.WM_COMMAND and wparam == dm.IDOK:
                state["open"] = False
            return 1

    monkeypatch.setattr(dm, "user32", FakeUser32())
    monkeypatch.setattr(dm, "find_blocking_modal_dialog", lambda: {"hwnd": 42, "title": "Modify"})
    monkeypatch.setattr(dm, "attach_to_window_desktop", lambda h: True)
    monkeypatch.setattr(dm, "_get_window_text_safe", lambda h: "Modify")
    monkeypatch.setattr(dm, "inspect_child_controls",
                        lambda h: {"buttons": [{"text": "BUTTON", "id": 3333}, {"text": "THUMB WHEEL", "id": 5555}]})

    r = dm.dismiss_dialog(action="ok")
    assert r["success"] is True
    assert (dm.WM_COMMAND, dm.IDOK) in state["posted"]
