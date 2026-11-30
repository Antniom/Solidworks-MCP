"""
Each merged tool must reach the same automation call the separate tool used to make.
The underlying SolidWorks methods were not changed by the merge, only the routing.
"""

from unittest.mock import MagicMock

import pytest

from solidworks_mcp import server as srv


@pytest.fixture()
def automation(monkeypatch):
    mock = MagicMock()
    mock.units.default_unit = "mm"
    mock._result.side_effect = lambda ok, msg, code=None, data=None: {"success": ok, "message": msg}
    monkeypatch.setattr(srv, "sw_automation", mock)
    return mock


@pytest.fixture()
def runner(monkeypatch):
    mock = MagicMock()
    mock.invoke_sdk_method.return_value = {"success": True, "details": "ok"}
    mock.execute_csharp.return_value = {"success": True}
    mock.execute_macro.return_value = {"success": True}
    mock.capture_views.return_value = {"success": True}
    monkeypatch.setattr(srv, "get_mecagent_runner", lambda: mock)
    monkeypatch.setenv("SW_MCP_ALLOW_EXEC", "1")
    return mock


def call(tool, /, **arguments):
    assert srv._validate_tool_arguments(tool, arguments) is None, srv._validate_tool_arguments(tool, arguments)
    return srv._dispatch_tool(tool, arguments)


def test_create_document(automation):
    call("create_document")
    automation.create_new_part.assert_called_once_with()
    call("create_document", type="assembly")
    automation.create_new_assembly.assert_called_once_with()
    call("create_document", type="drawing", paper_size="A3")
    automation.create_new_drawing.assert_called_once_with(paper_size="A3")


def test_create_sketch_on_plane_or_face_point(automation):
    call("create_sketch", plane="Top", offset=5.0)
    automation.create_sketch.assert_called_once_with(plane="Top", offset=5.0, face_index=None, unit="mm")
    call("create_sketch", face_point=[1, 2, 3], unit="inch")
    automation.create_sketch_on_face.assert_called_once_with(x=1, y=2, z=3, unit="inch")


def test_sketch_draw_routes_each_shape(automation):
    call("sketch_draw", shape="line", x1=0, y1=0, x2=10, y2=5, construction=True)
    automation.draw_line.assert_called_once_with(x1=0, y1=0, x2=10, y2=5, unit="mm", construction=True)
    call("sketch_draw", shape="circle", x=1, y=2, radius=3)
    automation.draw_circle.assert_called_once_with(x=1, y=2, radius=3, unit="mm")
    call("sketch_draw", shape="rectangle", x1=-5, y1=-2, x2=5, y2=2)
    automation.draw_rectangle.assert_called_once_with(x1=-5, y1=-2, x2=5, y2=2, unit="mm")
    call("sketch_draw", shape="arc", x=1, y=1, radius=4, start_angle=0, end_angle=180)
    automation.draw_arc_center.assert_called_once_with(cx=1, cy=1, radius=4, start_angle=0, end_angle=180, unit="mm")
    call("sketch_draw", shape="polygon", x=0, y=0, radius=6, sides=6, flats=True)
    automation.draw_polygon.assert_called_once_with(cx=0, cy=0, radius=6, sides=6, unit="mm", rotation=0.0, flats=True)
    call("sketch_draw", shape="profile", points=[[0, 0], [1, 0], [1, 1]])
    automation.draw_closed_profile.assert_called_once_with(points=[[0, 0], [1, 0], [1, 1]], unit="mm")
    call("sketch_draw", shape="text", text="AB", x=1, y=2, height=5, centered=True)
    kw = automation.draw_text.call_args.kwargs
    assert kw["text"] == "AB" and kw["height"] == 5 and kw["center"] is True and kw["unit"] == "mm"


def test_sketch_draw_names_missing_and_stray_arguments(automation):
    r = call("sketch_draw", shape="circle", x=0, y=0)
    assert r["success"] is False and "needs radius" in r["message"]
    r = call("sketch_draw", shape="line", x1=0, y1=0, x2=1, y2=1, radius=5)
    assert r["success"] is False and "does not use radius" in r["message"]
    r = call("sketch_draw", shape="arc", radius=3, start=[0, 0, 0], mid=[1, 1, 0])
    assert r["success"] is False  # 3-point arc with only two points
    automation.draw_circle.assert_not_called()
    automation.draw_line.assert_not_called()


def test_sketch_constrain_routes_each_action(automation):
    ents = [{"point": [0, 0]}, {"origin": True}]
    call("sketch_constrain", action="relation", relation="coincident", entities=ents)
    automation.add_sketch_relation.assert_called_once_with(relation="coincident", entities=ents, unit="mm")
    call("sketch_constrain", action="dimension", kind="diameter", entities=[{"segment": [5, 0]}], value=12)
    automation.add_sketch_dimension.assert_called_once_with(
        kind="diameter", entities=[{"segment": [5, 0]}], value=12, text_at=None, unit="mm")
    call("sketch_constrain", action="fully_define")
    automation.fully_define_sketch.assert_called_once_with(anchor_to_origin=True)
    r = call("sketch_constrain", action="relation", entities=ents)
    assert r["success"] is False and "relation" in r["message"]


@pytest.mark.parametrize("old", ["draw_line", "draw_circle", "draw_rectangle", "draw_arc", "draw_polygon",
                                 "draw_text", "draw_closed_profile", "add_sketch_relation",
                                 "add_sketch_dimension", "fully_define_sketch"])
def test_old_sketch_tool_names_point_to_the_merged_tool(old):
    msg = srv._validate_tool_arguments(old, {})
    assert msg and ("sketch_draw" in msg or "sketch_constrain" in msg)


def test_select_by_name_and_point(automation):
    call("select", by="name", target_type="plane", name="Front Plane")
    automation.select_entity.assert_called_with(
        target_type="plane", name="Front Plane", point=None, unit="mm", direction=None, mark=0, append=False)
    call("select", by="point", point=[0, 0, 10], append=True)
    automation.select_entity.assert_called_with(
        target_type="face", name=None, point=[0, 0, 10], unit="mm", direction=None, mark=0, append=True)


def test_select_by_geometry(automation):
    call("select", by="geometry", target_type="face", surface_type="cylinder", radius=5.0)
    kwargs = automation.select_by_geometry.call_args.kwargs
    assert kwargs["target_type"] == "face" and kwargs["surface_type"] == "cylinder" and kwargs["radius"] == 5.0
    assert kwargs["normal_tolerance"] == 0.05 and kwargs["unit"] == "mm" and kwargs["append"] is False


def test_select_by_centroid(automation):
    call("select", by="centroid", x=0, y=0, z=20)
    automation.find_face.assert_called_once_with(
        min_area=10.0, surface_type="plane", body_index=1, x=0, y=0, z=20, tolerance=0.5, select=True,
        append=False, mark=0)
    call("select", by="centroid", target_type="edge", x=5, locate_only=True, append=True, mark=1)
    automation.find_edge.assert_called_once_with(body_index=1, x=5, y=None, z=None, tolerance=0.5, select=False,
                                                 append=True, mark=1)


def test_select_by_path(automation, runner):
    call("select", by="path", path="Boss-Extrude1/Face[0]", append=True, mark=4)
    runner.invoke_sdk_method.assert_called_once_with(
        "selectByPath", {"path": "Boss-Extrude1/Face[0]", "multiSelect": True, "mark": 4})


def test_select_requires_a_method(automation):
    assert srv._validate_tool_arguments("select", {"name": "Front Plane"}) is not None


def test_list_topology(automation):
    call("list_topology", kind="faces", min_size=25.0)
    automation.list_faces.assert_called_once_with(body_index=1, min_area=25.0, max_count=60)
    call("list_topology", kind="edges", max_count=5)
    automation.list_edges.assert_called_once_with(body_index=1, min_length=0.0, max_count=5)


def test_get_feature_tree(automation, runner, monkeypatch):
    monkeypatch.setattr(srv, "_list_features_fixed", lambda: {"success": True, "message": "listed"})
    assert call("get_feature_tree")["message"] == "listed"
    call("get_feature_tree", detail="parametric")
    runner.invoke_sdk_method.assert_called_with("getFeatureTreeJson", {})
    call("get_feature_tree", detail="context", depth=3, target_path="Boss-Extrude1")
    runner.invoke_sdk_method.assert_called_with(
        "getContextFast", {"depth": 3, "targetPath": "Boss-Extrude1", "documentName": None})


def test_inspect_topology(automation, runner, monkeypatch):
    call("inspect_topology", path="Boss-Extrude1", show_equations=True)
    runner.invoke_sdk_method.assert_called_with("navigate", {"path": "Boss-Extrude1", "showEquations": True})
    # Edge analysis runs in Python (the runner's GetEdgeAnalysis ignored the face path).
    seen = {}
    monkeypatch.setattr(srv, "_edge_analysis_handler", lambda p: seen.update(path=p) or {"success": True})
    call("inspect_topology", path="Boss-Extrude1/Face[0]", edges=True)
    assert seen == {"path": "Boss-Extrude1/Face[0]"}


def test_capture_viewport_modes(automation, runner):
    call("capture_viewport", view_name="*Top")
    automation.capture_viewport.assert_called_once_with(filepath=None, view_name="*Top")
    call("capture_viewport", mode="overview", save_dir="C:/out")
    runner.capture_views.assert_called_once_with(save_dir="C:/out")
    call("capture_viewport", mode="showcase", display_style="realistic", eye_mm=[1, 2, 3])
    automation.render_showcase_viewport.assert_called_once_with(
        eye_mm=[1, 2, 3], target_mm=None, up_vec=None, display_style="realistic", filepath=None)


def test_transaction_and_checkpoints(automation, monkeypatch):
    call("transaction")
    automation.transaction.assert_called_with(action="begin", name="MCP batch")
    call("transaction", action="abort", name="holes")
    automation.transaction.assert_called_with(action="abort", name="holes")

    manager = MagicMock()
    manager.create_checkpoint.return_value = {"success": True, "message": "made", "checkpoint": {}}
    manager.rollback_checkpoint.return_value = {"success": True, "message": "rolled"}
    monkeypatch.setattr(srv, "get_checkpoint_manager", lambda: manager)
    doc = object()
    automation.get_active_doc.return_value = (doc, None)
    assert call("transaction", action="checkpoint", name="base", description="note")["success"] is True
    manager.create_checkpoint.assert_called_once_with(doc=doc, name="base", description="note")
    assert call("transaction", action="rollback", name="base")["message"] == "rolled"
    manager.rollback_checkpoint.assert_called_once_with(doc=doc, name="base")
    assert call("transaction", action="rollback")["success"] is False


def test_manage_parameters(automation):
    call("manage_parameters")
    automation.get_parameters.assert_called_once_with()
    call("manage_parameters", action="add", name="Width", expression="100mm")
    automation.add_parameter.assert_called_once_with(name="Width", expression="100mm", units="mm")
    call("manage_parameters", action="set", name="Width", expression="120mm", units="inch")
    automation.set_parameter.assert_called_once_with(name="Width", expression="120mm", units="inch")
    assert call("manage_parameters", action="set", name="Width")["success"] is False
    assert automation.set_parameter.call_count == 1


def test_execute_code_languages(automation, runner, monkeypatch):
    seen = {}
    monkeypatch.setattr(srv, "_execute_python_fixed", lambda code, **kw: seen.update(code=code, **kw) or {"success": True})
    call("execute_code", language="python", code="x = 1", read_only=True, reset_session=True)
    assert seen == {"code": "x = 1", "user_confirmed_risks": False, "reset_session": True,
                    "read_only": True, "auto_transaction": True}

    call("execute_code", language="csharp", code="1+1", read_only=True, reset_session=True, timeout_ms=5000)
    runner.reset_session.assert_called_once_with()
    # doc_type_hint feeds CS1061 cast repair; the mocked automation has no real document.
    runner.execute_csharp.assert_called_once_with(code="1+1", read_only_only=True, timeout_ms=5000, doc_type_hint=None)

    call("execute_code", language="csharp_macro", code="class DynamicClass {}", parameters=[1, "a"])
    runner.execute_macro.assert_called_once_with(
        code="class DynamicClass {}", parameters=[1, "a"], read_only_only=False, timeout_ms=120000)


def test_get_capabilities_includes_installation(automation, monkeypatch):
    monkeypatch.setattr(srv.CapabilityInspector, "get_system_capabilities", staticmethod(lambda app: {"addins": []}))
    monkeypatch.setattr(srv, "get_solidworks_info", lambda: {"found": True, "version": "2025"})
    data = call("get_capabilities")["data"]
    assert data["addins"] == [] and data["installation"]["version"] == "2025"


def test_renamed_runner_tools(automation, runner, monkeypatch):
    call("find_related_files", max_drawings_probed=10)
    runner.invoke_sdk_method.assert_called_with("findRelatedCadFiles", {"maxDrawingsProbed": 10})
    # The handler resolves the full dimension name before calling the runner.
    seen = {}
    monkeypatch.setattr(srv, "_modify_feature_parameter_by_path_handler", lambda a: seen.update(a) or {"success": True})
    call("modify_feature_by_path", feature_path="Boss-Extrude1", depth_mm=25)
    assert seen == {"feature_path": "Boss-Extrude1", "depth_mm": 25}


def test_modify_feature_by_path_sends_dimension_name(automation, runner):
    automation.get_dimensions.return_value = {"data": {"dimensions": [
        {"owner_feature": "Boss-Extrude1", "full_name": "D1@Boss-Extrude1@p.Part", "units": "mm"}]}}
    automation.get_active_doc.return_value = (MagicMock(), None)
    res = call("modify_feature_by_path", feature_path="Boss-Extrude1", depth_mm=25)
    runner.invoke_sdk_method.assert_called_with(
        "modifyFeatureParameterByPath", {"path": "Boss-Extrude1", "parameterId": "D1@Boss-Extrude1@p.Part", "value": "25.0"})
    assert res["success"] is True


def test_add_mate_passes_use_selection(automation):
    call("add_mate", mate_type="concentric", use_selection=True)
    assert automation.add_mate.call_args.kwargs["use_selection"] is True
    call("select", by="geometry", surface_type="cylinder", component="pin-1")
    assert automation.select_by_geometry.call_args.kwargs["component"] == "pin-1"


def test_old_names_explain_their_replacement():
    names = {t.name for t in srv._tool_definitions()}
    assert not set(srv._MERGED_TOOLS) & names
    for old, hint in srv._MERGED_TOOLS.items():
        message = srv._validate_tool_arguments(old, {})
        assert "merged" in message and hint in message
        assert hint.split()[0] in names, f"{old} points at a tool that does not exist"


def test_code_and_geometry_tools_are_tracked_as_mutating():
    assert {"execute_code", "manage_parameters", "modify_feature_by_path"} <= srv._PART_MUTATING_TOOLS
    assert srv._PART_MUTATING_TOOLS <= {t.name for t in srv._tool_definitions()}
