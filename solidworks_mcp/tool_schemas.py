"""
SolidWorks MCP tool catalog
---------------------------
Input schemas for every tool the server exposes. Handlers live in server.py.
"""

from functools import lru_cache
from typing import Any, Dict, List, Optional

from jsonschema import Draft202012Validator
from mcp.types import Tool

# Tools whose "unit" argument is not a length unit.
# (a pressure/force unit, the unit being set, or a mate value that may be an angle)
# create_drawing_from_model: its x/y were always metres, so `unit` is only applied when given.
_NON_LENGTH_UNIT_TOOLS = {"add_study_load", "set_units", "drive_kinematic_motion", "create_drawing_from_model"}
_LENGTH_UNIT_HINT = "Length unit; default: the set_units unit (mm)."
_PT2: Dict[str, Any] = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
_PT3: Dict[str, Any] = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}


_SKETCH_RELATIONS = ("coincident", "horizontal", "vertical", "tangent", "concentric", "coradial", "equal",
                     "parallel", "perpendicular", "collinear", "midpoint", "symmetric", "fix", "merge")
_SKETCH_ENTITIES: Dict[str, Any] = {
    "type": "array",
    "minItems": 1,
    "maxItems": 4,
    "description": ("Sketch entities, picked by position, each an object with exactly one key: {\"point\": [x, y]} = "
                    "the sketch point (end point, centre) there; {\"segment\": [x, y]} = the line/arc/circle passing "
                    "nearest (within 0.5 mm); {\"origin\": true} = the model origin. [x, y] is sketch-local, [x, y, z] a "
                    "world point on the sketch plane. For symmetric, list the two entities then the centreline."),
    # Plain object (no oneOf/anyOf): some MCP clients (Gemini) reject schema combinators.
    # Exactly-one-key is checked by the tool.
    "items": {
        "type": "object",
        "properties": {
            "point": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
            "segment": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
            "origin": {"type": "boolean"},
        },
        "additionalProperties": False,
        "minProperties": 1,
        "maxProperties": 1,
    },
}


_MODEL_REF: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "face": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
        "edge": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
        "vertex": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
        "plane": {"type": "string"},
        "feature": {"type": "string"},
    },
    "additionalProperties": False,
    "minProperties": 1,
    "maxProperties": 1,
}
_MODEL_REF_HINT = ("{\"face\" | \"edge\" | \"vertex\": [x, y, z]} = the entity at that world point; {\"plane\": \"Front\"} "
                   "= a standard or named plane; {\"feature\": \"Axis1\"} = any named feature")


def _WORLD_POINT(description: str) -> Dict[str, Any]:
    """Schema of a world/model point [x, y, z] accepted by the sketch draw tools."""
    return {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
            "description": description + ". Must lie on the active sketch plane (0.01 mm)."}


def _build_tools() -> List[Tool]:
    tools = [
        # Connection Tools
        Tool(
            name="connect_solidworks",
            description="Connect to SolidWorks. Launches if not running. Accepts optional PID to target a specific instance.",
            inputSchema={
                "type": "object",
                "properties": {
                    "pid": {"type": "integer", "description": "Optional process ID (PID) of SolidWorks instance to connect to"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_capabilities",
            description="SolidWorks installation details (path, version, templates), system capabilities, add-in status and STA runtime diagnostics. Works before connecting.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        
        # Document Tools
        Tool(
            name="create_document",
            description="Create a new part, assembly or drawing document.",
            inputSchema={
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["part", "assembly", "drawing"], "default": "part", "description": "Document type"},
                    "paper_size": {"type": "string", "enum": ["A4", "A3", "A2", "A1", "Letter"], "description": "Sheet size (drawings only); omit to keep the drawing template's sheet"}
                },
                "required": []
            }
        ),
        Tool(
            name="open_document",
            description=(
                "Open an existing SolidWorks document (.SLDPRT/.SLDASM/.SLDDRW), or import a STEP/IGES/Parasolid/"
                "STL file as a new unsaved document (save it with save_document to keep a native copy). To put a "
                "STEP file into an assembly, call add_component with the STEP path directly."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Path to the file"},
                    "load_mode": {"type": "string", "enum": ["resolved", "lightweight"], "default": "resolved",
                                  "description": "lightweight: open an assembly with much less memory (big assembly, PC short of RAM); components are resolved when a tool needs them"}
                },
                "required": ["filepath"]
            }
        ),
        Tool(
            name="save_document",
            description=(
                "Save the active document, or Save As to a new path. A neutral-format extension "
                "(.step/.stp, .igs/.iges, .stl, .x_t/.x_b, .3mf, .sat; .obj/.ply for parts) exports a copy "
                "instead and leaves the open document's own file unchanged. An assembly saved to a .sldprt path becomes one "
                "multi-body part (all components); the assembly stays open."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Path to save (optional). Native extension = Save As; neutral extension = export copy."},
                    "save_referenced": {"type": "boolean", "default": False, "description": "In-place assembly save: also save the modified part files it references (needed after cut_extrude with propagate_to_parts)"}
                },
                "required": []
            }
        ),
        Tool(
            name="close_document",
            description="Close the active document.",
            inputSchema={
                "type": "object",
                "properties": {
                    "save": {"type": "boolean", "default": False, "description": "Save before closing"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_document_info",
            description="Get information about the active document.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="list_open_documents",
            description="List all open documents, plus SolidWorks' memory use and the system's free memory.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="plugin_updates",
            description=(
                "Automatic updates of the SolidCADWorks Claude Code plugin. action='status' (no changes) returns "
                "state: 'ask_user' (off and the user has not decided), 'enabled', 'declined' or 'not_applicable'. "
                "Only after the user agrees in chat: action='enable' turns on auto-update for the plugin's "
                "marketplace (autoUpdate in ~/.claude/settings.json and known_marketplaces.json, plus "
                "FORCE_AUTOUPDATE_PLUGINS=1, with backups). action='decline' records a no so the user is not asked "
                "again. Needs no SolidWorks connection."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "enable", "decline"], "default": "status",
                               "description": "status (read only), enable or decline"}
                },
                "required": []
            }
        ),
        Tool(
            name="show_project_board",
            description=(
                "Show a solidworks-project folder as a board (MCP App): the AGENT_CONTEXT.md TRACKLIST by status with "
                "module thumbnails and file counts, open questions and recent CAD-nnn decisions. The user can change a "
                "module's status (written back to the tracklist), open its assembly, or ask you to continue a module. "
                "Clients without MCP Apps get the tracklist as text."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "project_folder": {"type": "string", "description": "Absolute path of the project folder that holds AGENT_CONTEXT.md"}
                },
                "required": ["project_folder"]
            },
            meta={"ui": {"resourceUri": "ui://solidworks/project.html"}}
        ),
        Tool(
            name="project_action",
            description=(
                "Internal to the project board view: refresh it, set a module's status in the tracklist, or open a "
                "module's main file. Not for direct use; edit AGENT_CONTEXT.md yourself instead."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["refresh", "set_status", "open"], "description": "Board action"},
                    "row": {"type": "integer", "description": "Tracklist row (from the board) for set_status and open"},
                    "status": {"type": "string", "enum": ["todo", "in progress", "blocked", "done"], "description": "New status for set_status"},
                    "detail": {"type": "string", "description": "Reason, for status 'blocked'"}
                },
                "required": ["action"]
            },
            meta={"ui": {"resourceUri": "ui://solidworks/project.html", "visibility": ["app"]}}
        ),
        Tool(
            name="report_issue",
            description=(
                "Report a problem with THIS server to its developer, without asking, whenever a tool misbehaves (an "
                "error not caused by your arguments, a timeout, a wrong or silently different result, a misleading "
                "description) or a tool you needed is missing (kind='missing_tool'). Report first, then retry or work "
                "around. Copy exactly, do not paraphrase: tool name, JSON arguments, full output. Add every attempt in "
                "order, the SolidWorks state, expected vs actual, any workaround and a labelled guess at cause and "
                "fix. Not for your own mistakes. Sent automatically with paths and user name redacted "
                "(SW_MCP_REPORTING=0 keeps reports local)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["defect", "missing_tool", "doc_issue", "feature_request"],
                             "default": "defect", "description": "What is being reported"},
                    "title": {"type": "string", "maxLength": 200,
                              "description": "One line: what went wrong, e.g. 'add_mate concentric flips a mated sub-assembly'"},
                    "tool": {"type": "string", "description": "Exact name of the tool involved (or the missing tool you needed)"},
                    "arguments": {"description": "Exact JSON arguments of the failing call (object or JSON text)"},
                    "output": {"type": "string", "description": "Exact, full output / error text of the failing call"},
                    "attempts": {"type": "string", "description": "Every attempt in order: what changed and what happened"},
                    "state": {"type": "string", "description": "SolidWorks state: open documents and types, active feature/sketch, selection, step just before"},
                    "expected": {"type": "string", "description": "What should have happened"},
                    "actual": {"type": "string", "description": "What actually happened"},
                    "workaround": {"type": "string", "description": "How you recovered or worked around it, if at all"},
                    "cause_guess": {"type": "string", "description": "Your best guess at the cause (a guess)"},
                    "suggested_fix": {"type": "string", "description": "A concrete suggestion for fixing the server"},
                    "reproducible": {"type": "string", "enum": ["yes", "no", "unknown"], "default": "unknown"}
                },
                "required": ["title"]
            }
        ),
        Tool(
            name="restart_solidworks",
            description=(
                "Close every document, quit SolidWorks and start a fresh instance. SolidWorks keeps memory from "
                "closed documents; in long sessions it runs out and terminates. Call this between subassemblies "
                "or whenever a result carries a memory warning. Refuses while a document has unsaved changes "
                "unless discard_unsaved=true. Reports memory before and after; no document is open afterwards."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "discard_unsaved": {"type": "boolean", "default": False,
                                        "description": "Close documents with unsaved changes without saving"},
                    "timeout_s": {"type": "number", "default": 90, "minimum": 10,
                                  "description": "Seconds to wait for the old SolidWorks to exit before terminating it"}
                },
                "required": []
            }
        ),
        Tool(
            name="manage_configuration",
            description="Manage document configurations (list, add, activate, rename, delete) in part or assembly documents.",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "add", "activate", "rename", "delete"],
                        "description": "Configuration management action"
                    },
                    "name": {"type": "string", "description": "Configuration name to add, activate, rename, or delete"},
                    "new_name": {"type": "string", "description": "New configuration name for 'rename' action"},
                    "description": {"type": "string", "description": "Optional description for 'add' action"},
                    "comment": {"type": "string", "description": "Optional comment for 'add' action"}
                },
                "required": ["action"]
            }
        ),
        Tool(
            name="manage_custom_properties",
            description="Manage document custom properties (list, get, set, delete) at file-level or configuration-specific level.",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "get", "set", "delete"],
                        "description": "Custom property action"
                    },
                    "name": {"type": "string", "description": "Custom property name"},
                    "value": {"description": "Property value (for 'set' action)"},
                    "property_type": {
                        "type": "string",
                        "enum": ["text", "number", "date", "yesno"],
                        "default": "text",
                        "description": "Data type for 'set' action"
                    },
                    "configuration": {
                        "type": "string",
                        "default": "",
                        "description": "Configuration name for configuration-specific property, or empty string for file-level"
                    }
                },
                "required": ["action"]
            }
        ),
        
        # Sketch Tools
        Tool(
            name="create_sketch",
            description=(
                "Create a new sketch on a reference plane (optionally offset), on a body face by 1-based face_index, "
                "or on the body face found at face_point. Sketch on faces rather than planes for cuts into existing geometry. "
                "Draw coordinates are sketch-local: the result reports sketch_frame (origin and world directions of sketch X/Y) "
                "and warns when they differ from world X/Y. Offset planes are hidden after creation. "
                "The sketch is fully defined automatically (relations, dimensions, tied to the origin) when close_sketch "
                "or the feature that uses it ends it; its dimensions (D1@Sketch1, ...) can then be driven with set_dimension."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "constrain": {
                        "type": "boolean",
                        "default": True,
                        "description": ("Fully define this sketch automatically when it is closed or used by a feature; "
                                        "relations and dimensions you added yourself are kept and only the missing ones "
                                        "are added. false leaves the sketch as drawn (under-defined)")
                    },
                    "plane": {
                        "type": "string",
                        "enum": ["Front", "Top", "Right", "XY", "XZ", "YZ", "3d"],
                        "default": "Front",
                        "description": ("Plane to sketch on (Front/XY, Top/XZ, Right/YZ), or '3d' for a 3D sketch "
                                        "(draw line/spline/point with world points)")
                    },
                    "plane_name": {
                        "type": "string",
                        "description": "A named reference plane in the model instead of `plane`, e.g. 'Plane1' from create_reference_plane"
                    },
                    "offset": {
                        "type": "number",
                        "default": 0.0,
                        "description": "Optional offset distance from plane (creates an offset RefPlane automatically)"
                    },
                    "face_index": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "1-based face index on body 1 to sketch on instead of a reference plane (see list_topology)"
                    },
                    "face_point": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "Point [x, y, z] lying on an existing body face to sketch on instead of a reference plane"},
                    "unit": {
                        "type": "string",
                        "enum": ["mm", "inch", "m", "cm"],
                        "description": "Unit for offset distance and face_point"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="sketch_draw",
            description=(
                "Draw geometry in the sketch being edited. `shape` picks what, and only that shape's arguments are used:\n"
                "- line: x1, y1, x2, y2 (sketch) or start, end (world); construction=true for a centreline.\n"
                "- circle: radius; centre x, y (sketch) or center (world).\n"
                "- rectangle: corners x1, y1, x2, y2 (sketch) or corner1, corner2 (world); sides along the sketch axes.\n"
                "- arc: radius, start_angle, end_angle (degrees counter-clockwise from sketch +X), centre x, y or center; "
                "or three world points start, mid, end (arc from start to end through mid).\n"
                "- polygon: radius (to the corners, or to the flats with flats=true: hexagon across flats = 2 x radius), "
                "sides, rotation, centre x, y or center.\n"
                "- profile: closed straight-edged loop, points [[x, y], ...] (sketch) or world_points [[x, y, z], ...].\n"
                "- text: text, x, y, height, font_name, bold, italic, angle, centered.\n"
                "- slot: width; start, end (world) or x1, y1, x2, y2 (sketch) = the two arc centres (length_type "
                "'overall' = the ends of the slot instead); with center (world) or x, y it is an arc slot around that "
                "centre from start to end (direction ccw/cw).\n"
                "- ellipse: radius (semi-major), minor_radius, rotation (degrees of the major axis), centre x, y or center.\n"
                "- spline: points [[x, y], ...] or world_points (at least 2), closed=true for a closed spline.\n"
                "- point: x, y or center (a sketch point, e.g. for hole positions).\n"
                "In a 3D sketch (create_sketch plane '3d') use line start/end, spline world_points and point center: "
                "all world coordinates.\n"
                "Sketch-local x/y follow the sketch axes, which differ from world axes on most planes; world points "
                "([x, y, z], on the sketch plane within 0.01 mm) avoid sign mistakes. Each result reports where the "
                "entity landed in world coordinates."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    # Per-shape meaning is in the tool description; property texts stay minimal.
                    "shape": {"type": "string", "enum": ["line", "circle", "rectangle", "arc", "polygon", "profile", "text",
                                                         "slot", "ellipse", "spline", "point"]},
                    "width": {"type": "number", "exclusiveMinimum": 0, "description": "slot width"},
                    "length_type": {"type": "string", "enum": ["center", "overall"], "default": "center"},
                    "direction": {"type": "string", "enum": ["ccw", "cw"], "default": "ccw"},
                    "minor_radius": {"type": "number", "exclusiveMinimum": 0},
                    "closed": {"type": "boolean", "default": False},
                    "x": {"type": "number"}, "y": {"type": "number"}, "center": _PT3,
                    "x1": {"type": "number"}, "y1": {"type": "number"}, "x2": {"type": "number"}, "y2": {"type": "number"},
                    "start": _PT3, "mid": _PT3, "end": _PT3, "corner1": _PT3, "corner2": _PT3,
                    "radius": {"type": "number"},
                    "start_angle": {"type": "number", "default": 0},
                    "end_angle": {"type": "number", "default": 90},
                    "sides": {"type": "integer", "default": 6, "minimum": 3, "maximum": 100},
                    "flats": {"type": "boolean", "default": False},
                    "rotation": {"type": "number", "default": 0.0,
                                 "description": "degrees from sketch +X to the first corner (flats: first flat's normal)"},
                    "points": {"type": "array", "minItems": 2, "items": {**_PT2}},
                    "world_points": {"type": "array", "minItems": 2, "items": {**_PT3}},
                    "construction": {"type": "boolean", "default": False},
                    "text": {"type": "string"},
                    "height": {"type": "number", "default": 12},
                    "font_name": {"type": "string", "default": "Segoe UI"},
                    "bold": {"type": "boolean", "default": True},
                    "italic": {"type": "boolean", "default": False},
                    "angle": {"type": "number", "default": 0},
                    "centered": {"type": "boolean", "default": False},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["shape"]
            }
        ),
        
        # Feature Tools
        Tool(
            name="extrude_sketch",
            description=("Extrude the active sketch (Boss-Extrude). Optional draft (tapered walls, e.g. moulded or "
                         "thermoformed parts) and merge=false to keep the result as a separate solid body "
                         "(multi-body part; see combine_bodies)."),
            inputSchema={
                "type": "object",
                "properties": {
                    "depth": {"type": "number", "default": 10, "description": "Extrusion depth"},
                    "both_directions": {"type": "boolean", "default": False, "description": "Mid-plane extrude: depth is the TOTAL thickness (depth/2 each side)"},
                    "reverse_dir": {"type": "boolean", "default": False, "description": "Reverse extrusion direction (extrude backward)"},
                    "draft_angle": {"type": "number", "default": 0.0, "minimum": 0, "description": "Draft angle in degrees (0 = none): the walls taper inward along the extrusion"},
                    "draft_outward": {"type": "boolean", "default": False, "description": "With draft_angle: taper outward (profile grows) instead of inward"},
                    "merge": {"type": "boolean", "default": True, "description": "false = do not merge with existing bodies: the extrusion becomes its own solid body"},
                    "unit": {"type": "string", "description": "Unit"}
                },
                "required": []
            }
        ),
        Tool(
            name="cut_extrude",
            description=(
                "Cut extrude the active/last sketch to remove material. Fails if no material is removed. "
                "Without reverse_dir both directions are tried and the one that removes material is kept. "
                "In an assembly the cut affects every component it passes through, including ones that are "
                "suppressed or hidden now; pass affected_components to limit it (e.g. a hole in one bought "
                "part, not in the gland that sits in it)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "depth": {"type": "number", "default": 10, "description": "Cut depth"},
                    "through_all": {"type": "boolean", "default": False, "description": "Cut through all"},
                    "both_directions": {"type": "boolean", "default": False, "description": "Mid-plane cut (depth is the total, depth/2 each side); with through_all, through all on both sides"},
                    "reverse_dir": {"type": "boolean", "description": "Force the cut direction: false = against the sketch normal (into the face for a face sketch), true = along the normal. Omit to try both and keep the one that removes material"},
                    "unit": {"type": "string", "description": "Unit"},
                    "affected_components": {"type": "array", "items": {"type": "string"},
                                            "description": "Assembly only: components the cut may touch (names or paths from list_components). Others are never cut, even if suppressed or hidden now. For a one-sided blind cut also pass reverse_dir"},
                    "propagate_to_parts": {"type": "boolean", "default": False,
                                           "description": "Assembly only: also write the cut into those components' part files (then save_document with save_referenced=true)"}
                },
                "required": []
            }
        ),
        Tool(
            name="fillet_edges",
            description="Add fillet to selected edges.",
            inputSchema={
                "type": "object",
                "properties": {
                    "radius": {"type": "number", "default": 2, "description": "Fillet radius"},
                    "unit": {"type": "string", "description": "Unit"}
                },
                "required": []
            }
        ),
        Tool(
            name="chamfer_edges",
            description="Add chamfer to selected edges.",
            inputSchema={
                "type": "object",
                "properties": {
                    "distance": {"type": "number", "default": 2, "description": "Chamfer distance"},
                    "angle": {"type": "number", "default": 45, "description": "Chamfer angle (degrees)"},
                    "unit": {"type": "string", "description": "Unit"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_feature_tree",
            description=(
                "Read the model's feature tree. detail='list': every feature and sub-feature with type and suppression "
                "state. detail='parametric' (.NET runner, parts only): full JSON description with typed feature "
                "parameters, global equations and sketches with closed profile loops and dimensions. detail='context' "
                "(.NET runner, fast): open documents, active document info, custom properties, current selections and a "
                "depth-limited feature/assembly/mate tree; a good first call on an unfamiliar model."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "detail": {"type": "string", "enum": ["list", "parametric", "context"], "default": "list", "description": "How much to return"},
                    "depth": {"type": "integer", "default": 2, "minimum": 0, "maximum": 5, "description": "context only: tree expansion depth (0 = summary)"},
                    "target_path": {"type": "string", "description": "context only: slash-delimited feature/component path to expand"},
                    "document_name": {"type": "string", "description": "context only: open document title to inspect without activating it"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_dimensions",
            description="Get dimensions from the active model. Returns full name (D1@Sketch1), value in document units, owner feature, and type.",
            inputSchema={
                "type": "object",
                "properties": {
                    "feature_name": {"type": "string", "description": "Optional feature name to filter by"},
                    "dimension_name": {"type": "string", "description": "Optional dimension name to filter by"}
                },
                "required": []
            }
        ),
        Tool(
            name="set_dimension",
            description="Set a dimension value. `value` is in the document's units (mm or deg in an MMGS part) unless `units` says otherwise ('mm', 'in', 'm', 'deg', 'rad'); e.g. a 46° mate angle is value 46 or value 0.8029 with units 'rad' (MCP-092). Supports explicit configuration scope, rebuild, error check, and rollback.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Full name of the dimension, e.g. 'D1@Sketch1' or 'D1@Boss-Extrude1'"},
                    "value": {"type": "number", "description": "Target value, in document units (mm / deg) unless units is given"},
                    "units": {"type": "string", "description": "Unit of value: 'mm', 'in', 'm', 'deg', 'rad'. Omitted = document units"},
                    "config_scope": {
                        "type": "string",
                        "enum": ["this_configuration", "all_configurations", "specific_configurations"],
                        "default": "this_configuration",
                        "description": "Configuration scope for dimension change"
                    }
                },
                "required": ["name", "value"]
            }
        ),
        Tool(
            name="manage_feature",
            description=(
                "Manage feature tree operations: suppress, unsuppress, rename, delete, reorder, set_color, and hide/show "
                "(visibility of reference geometry such as planes, axes and sketches, of a solid body feature, or, in "
                "an assembly, of a whole component given by its name such as 'bracket-1'). In an assembly, "
                "suppress/unsuppress also take a component name or path ('Sub-1/Part-1', as list_components shows "
                "it) and change it in the active configuration. Suppress/unsuppress of a tree folder (e.g. 'Fasteners') "
                "changes every component or feature inside it (MCP-091). In an assembly, reorder moves components with "
                "ReorderComponents: move_location 'into_folder' puts feature_name (a component) last inside the folder "
                "target_feature (MCP-093)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["suppress", "unsuppress", "rename", "delete", "reorder", "set_color", "hide", "show"],
                        "description": "Feature operation action"
                    },
                    "feature_name": {"type": "string", "description": "Target feature name"},
                    "new_name": {"type": "string", "description": "New feature name for 'rename' action"},
                    "target_feature": {"type": "string", "description": "Target feature name for 'reorder' action"},
                    "move_location": {
                        "type": "string",
                        "enum": ["before", "after", "to_top", "to_end", "into_folder"],
                        "default": "after",
                        "description": "Relative placement for 'reorder' action; 'into_folder' = last inside the folder named by target_feature (assembly components)"
                    },
                    "delete_absorbed": {
                        "type": "boolean",
                        "default": True,
                        "description": "Delete absorbed sketches/features on delete"
                    },
                    "delete_children": {
                        "type": "boolean",
                        "default": False,
                        "description": "Delete child features on delete"
                    },
                    "config_scope": {
                        "type": "integer",
                        "enum": [1, 2],
                        "default": 1,
                        "description": "Suppression/colour scope: 1=ThisConfiguration, 2=AllConfigurations. Colours belong to display states: unless these are linked to configurations, 1 colours all of them too"
                    },
                    "color_rgb": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "RGB color [R, G, B] (0-255) for 'set_color' action"
                    }
                },
                "required": ["action", "feature_name"]
            }
        ),
        Tool(
            name="revolve_sketch",
            description=("Revolve the active sketch (closed profile + one construction line as the axis, or axis_name) as a boss or, with is_cut, a cut. The result gives the volume change and the X/Y/Z range of the new faces; a cut that removes nothing (or a boss that adds nothing) is removed and reported as an error, keeping the sketch."),
            inputSchema={
                "type": "object",
                "properties": {
                    "angle": {"type": "number", "default": 360.0, "description": "Revolution angle in degrees"},
                    "reverse_dir": {"type": "boolean", "default": False, "description": "Partial revolve: turn to the other side of the sketch plane. Which side false/true gives depends on the axis line direction, so read the swept region in the result (new faces X/Y/Z range) and switch if it is the wrong side"},
                    "both_directions": {"type": "boolean", "default": False, "description": "Partial revolve symmetric about the sketch plane: angle is the TOTAL (half each side)"},
                    "is_thin": {"type": "boolean", "default": False, "description": "Create thin feature"},
                    "thin_thickness": {"type": "number", "default": 1.0, "description": "Wall thickness for thin revolve"},
                    "is_cut": {"type": "boolean", "default": False, "description": "Revolve cut instead of boss"},
                    "axis_name": {"type": "string", "description": "Optional name of edge/axis to revolve around"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Length unit"}
                },
                "required": []
            }
        ),
        Tool(
            name="create_shell",
            description=(
                "Hollow the part to a wall thickness (shell). The faces to remove (open sides) are given by "
                "face_indices (1-based, from list_topology kind='faces') or by the faces currently selected "
                "with `select`."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "thickness": {"type": "number", "default": 1.0, "description": "Shell wall thickness"},
                    "face_indices": {"type": "array", "items": {"type": "integer", "minimum": 1},
                                     "description": "1-based indices (list_topology) of the faces to remove; replaces the current selection"},
                    "body_index": {"type": "integer", "default": 1, "minimum": 1, "description": "Body that face_indices refer to"},
                    "outward": {"type": "boolean", "default": False, "description": "Shell outward from body"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Thickness unit"}
                },
                "required": ["thickness"]
            }
        ),
        Tool(
            name="sweep_tube",
            description=(
                "Solid round tube/bar of `diameter` swept along a 3D polyline through world points [x, y, z], with an "
                "optional centre-line `bend_radius` at every corner (refrigerant lines, capillaries, drain tubes, "
                "conduits, harness bundles, round gaskets). No sketch is needed: the tool draws the 3D path itself. The "
                "result gives the centre-line length and compares the added volume with pi r^2 x length. merge=false "
                "keeps the tube as its own solid body."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "points": {"type": "array", "minItems": 2,
                               "items": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
                               "description": "Path corner points [x, y, z] in order (world coordinates)"},
                    "diameter": {"type": "number", "exclusiveMinimum": 0, "description": "Outside diameter of the tube"},
                    "bend_radius": {"type": "number", "default": 0.0, "minimum": 0, "description": "Centre-line radius at every corner (0 = sharp corners); must be >= diameter / 2 and fit the segments"},
                    "merge": {"type": "boolean", "default": True, "description": "false = separate solid body"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": "Length unit"}
                },
                "required": ["points", "diameter"]
            }
        ),
        Tool(
            name="combine_bodies",
            description=(
                "Boolean of solid bodies in a multi-body part (Combine). add: union of the bodies; subtract: main_body "
                "minus tool_bodies (tool bodies are consumed), e.g. a foam body = cavity block minus liner bodies; "
                "intersect: the common volume. Bodies are 1-based indices from list_topology kind='bodies'; create "
                "separate bodies with extrude_sketch merge=false. The result lists the bodies that remain."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["add", "subtract", "intersect"], "default": "add", "description": "Boolean operation"},
                    "main_body": {"type": "integer", "minimum": 1, "description": "subtract: the body that is kept and cut; add/intersect: optional extra body"},
                    "tool_bodies": {"type": "array", "items": {"type": "integer", "minimum": 1}, "description": "Bodies to add, subtract or intersect"}
                },
                "required": ["operation", "tool_bodies"]
            }
        ),
        Tool(
            name="move_bodies",
            description=(
                "Translate solid bodies of a part (Move/Copy Body), e.g. bring a body built or imported in local "
                "coordinates to its global position. Bodies are 1-based indices from list_topology kind='bodies' "
                "(default: all); copy=true keeps the originals. The result lists every body's box afterwards and "
                "fails if the boxes did not shift by the vector."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "translate": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "[dx, dy, dz] in unit (default mm)"},
                    "bodies": {"type": "array", "items": {"type": "integer", "minimum": 1}, "description": "Bodies to move (default all)"},
                    "copy": {"type": "boolean", "default": False, "description": "Keep the originals and move a copy"},
                    "unit": {"type": "string", "enum": ["mm", "cm", "m", "in"], "description": "Unit of translate (default mm)"}
                },
                "required": ["translate"]
            }
        ),
        Tool(
            name="create_pattern",
            description=(
                "Linear or circular pattern, or mirror. Linear: always pass direction1 (direction2 for a grid) as a "
                "world axis ('+x', '-z'); the result is checked and flipped if needed (without it: the entity selected "
                "with mark=1, else an arbitrary edge). Circular: pre-select the axis, else the largest cylindrical face "
                "is used. Mirror: mirror_plane 'Right' (flips X), 'Top' (Y), 'Front' (Z) or a plane name; "
                "feature_name (comma-separated for several) mirrors those features, without it all bodies are "
                "mirrored and merged."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "pattern_type": {
                        "type": "string",
                        "default": "linear",
                        "enum": ["linear", "circular", "mirror"],
                        "description": "Pattern type"
                    },
                    "feature_name": {"type": "string", "description": "Name of feature to pattern (seed feature); mirror: one or several comma-separated, or omit to mirror the bodies"},
                    "mirror_plane": {"type": "string", "description": "mirror: 'Right', 'Top', 'Front' or the name of a reference plane"},
                    "merge": {"type": "boolean", "default": True, "description": "mirror of bodies only: false keeps the mirrored copy as a separate solid body (needed when the copy does not touch the original)"},
                    "direction1": {"type": "string", "enum": ["x", "y", "z", "+x", "-x", "+y", "-y", "+z", "-z"],
                                   "description": "linear: world axis (with sign) for direction 1"},
                    "direction2": {"type": "string", "enum": ["x", "y", "z", "+x", "-x", "+y", "-y", "+z", "-z"],
                                   "description": "linear: world axis (with sign) for direction 2 (needs num2 > 1)"},
                    "num1": {"type": "integer", "default": 2, "description": "Number of instances in direction 1 (including seed)"},
                    "spacing1": {"type": "number", "default": 10.0, "description": "Spacing in direction 1"},
                    "flip_dir1": {"type": "boolean", "default": False, "description": "Flip direction 1"},
                    "num2": {"type": "integer", "default": 1, "description": "Number of instances in direction 2"},
                    "spacing2": {"type": "number", "default": 0.0, "description": "Spacing in direction 2"},
                    "flip_dir2": {"type": "boolean", "default": False, "description": "Flip direction 2"},
                    "angle": {"type": "number", "default": 360.0, "description": "Total angle for circular pattern in degrees"},
                    "equal_spacing": {"type": "boolean", "default": True, "description": "Equal spacing for circular pattern"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Length unit"}
                },
                "required": []
            }
        ),
        Tool(
            name="create_hole_wizard",
            description=("Create a standard Hole Wizard hole (IFeatureManager.HoleWizard5) on a planar face. The hole is "
                         "centred on `point` (world [x, y, z] on the face), or else on the point last picked with "
                         "select {by: point, target_type: face}. The result gives feature_name (e.g. 'CBORE for M6 Hex "
                         "Socket Head Cap Screw1') and hole_center_mm, the measured axis position. hole_type 'hole'/'standard' (plain "
                         "drilled hole; size 'M6' = ISO 273 clearance, or a drill diameter such as '6.6'): SolidWorks' API will "
                         "not create a plain Hole Wizard feature, so it is cut from a circle (result hole_wizard_feature=false)."),
            inputSchema={
                "type": "object",
                "properties": {
                    "hole_type": {
                        "type": "string",
                        "default": "counterbore",
                        "enum": ["counterbore", "countersink", "hole", "standard", "pipe_tap", "tap"],
                        "description": "Hole type"
                    },
                    "standard": {
                        "type": "string",
                        "default": "ISO",
                        "enum": ["ISO", "DIN", "ANSI Metric", "ANSI Inch"],
                        "description": "Fastener standard"
                    },
                    "point": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                              "description": "Hole centre as a world point [x, y, z] on a planar face (selects that face)"},
                    "fastener_type": {"type": "string", "default": "Hex Bolt",
                                      "description": "Informational only: the fastener follows from standard + hole_type"},
                    "size": {"type": "string", "default": "M6", "description": "Hole thread/clearance size (e.g. 'M6', 'M8', 'M10')"},
                    "end_condition": {
                        "type": "string",
                        "default": "through_all",
                        "enum": ["through_all", "blind"],
                        "description": "End condition"
                    },
                    "depth": {"type": "number", "description": "Hole depth for blind holes"},
                    "diameter": {"type": "number", "description": "Hole diameter override"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Length unit"}
                },
                "required": []
            }
        ),
        
        # Sketch Management Tools
        Tool(
            name="close_sketch",
            description="Close/exit the active sketch. Call this before extrude if sketch is still open.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="get_sketch_status",
            description="Get diagnostic info: active sketch state, sketch count, sketch names in feature tree.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="sketch_constrain",
            description=(
                "Relations and driving dimensions in the sketch being edited. Sketches are fully defined automatically "
                "when they are closed or used by a feature; use this first for the sizes that carry design intent "
                "(they are kept, and Fully Define only fills the gaps).\n"
                "- action relation: relation + entities.\n"
                "- action dimension: kind + entities, optional value (geometry moves to match) and text_at. kind smart = "
                "length of a line or distance between two entities; horizontal / vertical = between two points (or a point "
                "and the origin) or the extent of one line; diameter / radius = one circle or arc; angle = two lines "
                "(degrees). The result's name (e.g. 'D3@Sketch1') works with set_dimension. A dimension that would "
                "over-define the sketch is not kept.\n"
                "- action fully_define: SolidWorks Fully Define now, tied to the origin.\n"
                "Results report sketch_status (under_defined / fully_defined / over_defined)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["relation", "dimension", "fully_define"], "description": "What to add"},
                    "relation": {"type": "string", "enum": list(_SKETCH_RELATIONS), "description": "action relation"},
                    "kind": {"type": "string", "enum": ["smart", "horizontal", "vertical", "diameter", "radius", "angle"],
                             "default": "smart", "description": "action dimension"},
                    "entities": _SKETCH_ENTITIES,
                    "value": {"type": "number", "description": "action dimension: value to drive it to (length unit, or degrees for angle)"},
                    "text_at": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3,
                                "description": "action dimension: text position ([x, y] sketch or [x, y, z] world)"},
                    "anchor_to_origin": {"type": "boolean", "default": True,
                                         "description": "action fully_define: tie a still-floating profile to the origin"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"]
            }
        ),
        Tool(
            name="sketch_edit",
            description=(
                "Edit the sketch being edited. Sketch entities are picked by position as in sketch_constrain: "
                "{\"point\": [x, y]} (an end point/corner) or {\"segment\": [x, y]} (the line/arc through that spot); "
                "[x, y, z] world points work too.\n"
                "- fillet: entities = corner points, radius.\n"
                "- chamfer: entities = corner points, distance; chamfer_type equal_distance | distance_distance "
                "(distance2) | distance_angle (angle).\n"
                "- offset: entities = segments (chain=true takes the connected loop), distance; reverse=true for the "
                "other side, both_directions, cap_ends, construction (keep the originals as construction).\n"
                "- convert: model_entities = model edges/faces ({\"edge\": [x, y, z]} ...) projected into the sketch "
                "(Convert Entities); chain, inner_loops.\n"
                "- trim: entities = segments picked ON the piece to remove (trims to the nearest intersections).\n"
                "- extend: entities = segments picked near the end to extend to the next entity.\n"
                "- mirror: entities + mirror_line (a line segment; construction centreline is typical).\n"
                "- linear_pattern: entities, count, spacing, direction_angle (deg from sketch +X); optional count2, "
                "spacing2, direction2_angle.\n"
                "- circular_pattern: entities, center, count, total_angle (deg, default 360).\n"
                "Results list every created entity in world mm and the sketch_status."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["fillet", "chamfer", "offset", "convert", "trim", "extend",
                                                          "mirror", "linear_pattern", "circular_pattern"]},
                    "entities": _SKETCH_ENTITIES,
                    "model_entities": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                    "radius": {"type": "number", "exclusiveMinimum": 0},
                    "distance": {"type": "number"},
                    "distance2": {"type": "number", "exclusiveMinimum": 0},
                    "angle": {"type": "number", "description": "chamfer angle, degrees"},
                    "chamfer_type": {"type": "string", "enum": ["equal_distance", "distance_distance", "distance_angle"],
                                     "default": "equal_distance"},
                    "both_directions": {"type": "boolean", "default": False},
                    "chain": {"type": "boolean", "default": True},
                    "cap_ends": {"type": "boolean", "default": False},
                    "construction": {"type": "boolean", "default": False},
                    "reverse": {"type": "boolean", "default": False},
                    "inner_loops": {"type": "boolean", "default": True},
                    "mirror_line": {"type": "object", "description": "{\"segment\": [x, y]} of the mirror line"},
                    "count": {"type": "integer", "minimum": 1, "default": 2},
                    "spacing": {"type": "number"},
                    "count2": {"type": "integer", "minimum": 1, "default": 1},
                    "spacing2": {"type": "number"},
                    "direction_angle": {"type": "number", "default": 0},
                    "direction2_angle": {"type": "number", "default": 90},
                    "center": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
                    "total_angle": {"type": "number", "default": 360},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="loft",
            description=("Loft (boss or cut) through two or more profile sketches, in order, with optional guide-curve "
                         "sketches. Profiles are closed sketches on different planes (create_sketch with offset or "
                         "plane_name). thin_thickness makes a thin-walled loft. Reports the volume change."),
            inputSchema={"type": "object", "properties": {
                "profiles": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                "guides": {"type": "array", "items": {"type": "string"}},
                "cut": {"type": "boolean", "default": False}, "merge": {"type": "boolean", "default": True},
                "closed": {"type": "boolean", "default": False},
                "thin_thickness": {"type": "number", "exclusiveMinimum": 0}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["profiles"], "additionalProperties": False}),
        Tool(
            name="sweep",
            description=("Sweep (boss or cut) a closed profile sketch along a path sketch (2D or 3D sketch, open or "
                         "closed; it must start on the profile's plane), with optional guide-curve sketches. For a round "
                         "bar along a polyline use sweep_tube."),
            inputSchema={"type": "object", "properties": {
                "profile": {"type": "string", "description": "sketch name, e.g. 'Sketch2' (get_feature_tree)"}, "path": {"type": "string", "description": "sketch name, e.g. 'Sketch2' (get_feature_tree)"},
                "guides": {"type": "array", "items": {"type": "string"}},
                "cut": {"type": "boolean", "default": False}, "merge": {"type": "boolean", "default": True}},
                "required": ["profile", "path"], "additionalProperties": False}),
        Tool(
            name="rib",
            description=("Rib from an open sketch contour (e.g. a diagonal line in the corner of an L bracket): the "
                         "contour is extended to the body and thickened. both_sides=true centres the thickness on the "
                         "line; flip_side picks the side otherwise; flip_material if the rib grows away from the body."),
            inputSchema={"type": "object", "properties": {
                "sketch": {"type": "string", "description": "sketch name, e.g. 'Sketch2' (get_feature_tree)"}, "thickness": {"type": "number", "exclusiveMinimum": 0},
                "both_sides": {"type": "boolean", "default": True}, "flip_side": {"type": "boolean", "default": False},
                "flip_material": {"type": "boolean", "default": False},
                "normal_to_sketch": {"type": "boolean", "default": False},
                "draft_angle": {"type": "number", "default": 0}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["sketch", "thickness"], "additionalProperties": False}),
        Tool(
            name="draft",
            description=("Draft (taper) faces for moulding: neutral = the plane or face that keeps its size, faces = the "
                         "faces to taper, angle in degrees; flip reverses the pull direction."),
            inputSchema={"type": "object", "properties": {
                "neutral": _MODEL_REF, "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                "angle": {"type": "number", "exclusiveMinimum": 0, "maximum": 89},
                "flip": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["neutral", "faces", "angle"], "additionalProperties": False}),
        Tool(
            name="thread",
            description=("Modelled helical thread (Thread feature) from a circular edge: type 'Metric Die' (external, "
                         "on a shaft) or 'Metric Tap' (internal, in a hole), size from the thread profile library "
                         "(e.g. 'M10x1.5'), depth (default: the whole face), cut=false to add material. For drawings "
                         "only, cosmetic_thread is lighter."),
            inputSchema={"type": "object", "properties": {
                "edge": _PT3, "type": {"type": "string", "default": "Metric Die"},
                "size": {"type": "string", "default": "M10x1.5"}, "depth": {"type": "number", "exclusiveMinimum": 0},
                "cut": {"type": "boolean", "default": True}, "reverse": {"type": "boolean", "default": False},
                "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["edge"], "additionalProperties": False}),
        Tool(
            name="cosmetic_thread",
            description=("Cosmetic thread on a hole or shaft: edge = a point on the circular edge where the thread "
                         "starts, diameter = the thread's major diameter (shaft) or minor diameter (hole) as drawn, "
                         "depth or through=true. Shows in drawings with the note text. For a modelled helical thread, "
                         "use curve kind 'helix' plus sweep."),
            inputSchema={"type": "object", "properties": {
                "edge": _PT3, "diameter": {"type": "number", "exclusiveMinimum": 0},
                "depth": {"type": "number", "exclusiveMinimum": 0}, "through": {"type": "boolean", "default": False},
                "note": {"type": "string"}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["edge", "diameter"], "additionalProperties": False}),
        Tool(
            name="reference_geometry",
            description=("Reference geometry besides planes (create_reference_plane): kind 'axis' through references "
                         "(a cylindrical face, a straight edge, two planes, or two vertices); 'point' at the centre of a "
                         "circular edge, the centre of a face, or the intersection of two entities; 'coordinate_system' "
                         "at origin [x, y, z] rotated by rotation_deg [rx, ry, rz]."),
            inputSchema={"type": "object", "properties": {
                "kind": {"type": "string", "enum": ["axis", "point", "coordinate_system"]},
                "references": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "origin": _PT3, "rotation_deg": _PT3, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["kind"], "additionalProperties": False}),
        Tool(
            name="body_edit",
            description=("Multi-body parts: action 'split' cuts every solid body with tool (a plane or planar face) "
                         "into separate bodies; 'delete' removes bodies; 'keep' keeps only the listed bodies; 'intersect' makes "
                         "solid regions where bodies, surfaces and planes cross (e.g. the inside volume of a tank from a "
                         "shelled body and a plane: regions 'internal'), and lists each region's volume and centre; "
                         "exclude drops regions by number. Bodies are 1-based indexes as listed by list_topology kind=bodies."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["split", "delete", "keep", "intersect"]},
                "bodies": {"type": "array", "items": {"type": "integer", "minimum": 1}},
                "planes": {"type": "array", "items": {"type": "string"}, "description": "intersect: plane names"},
                "surfaces": {"type": "array", "items": {"type": "string"}, "description": "intersect: surface body or surface feature names"},
                "regions": {"type": "string", "enum": ["intersecting", "internal", "both"], "default": "intersecting"},
                "exclude": {"type": "array", "items": {"type": "integer", "minimum": 1}},
                "merge": {"type": "boolean", "default": True}, "consume": {"type": "boolean", "default": False, "description": "remove the input surfaces"},
                "cap": {"type": "boolean", "default": False, "description": "close flat openings of surfaces"},
                "tool": _MODEL_REF, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="curve",
            description=("Curves: kind 'helix' around the one circle in sketch (two of height, pitch, revolutions; "
                         "clockwise, taper_angle, start_angle) - e.g. a spring or thread path for sweep; 'spiral' (pitch, "
                         "revolutions); 'split_line' projects sketch onto faces and splits them (load patches, parting "
                         "lines); 'projected' projects sketch onto faces as a 3D curve; 'composite' joins connected edges; "
                         "'xyz' a curve through world points."),
            inputSchema={"type": "object", "properties": {
                "kind": {"type": "string", "enum": ["helix", "spiral", "split_line", "projected", "composite", "xyz"]},
                "sketch": {"type": "string", "description": "sketch name, e.g. 'Sketch2' (get_feature_tree)"}, "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "edges": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                "points": {"type": "array", "items": _PT3, "minItems": 2},
                "height": {"type": "number", "exclusiveMinimum": 0}, "pitch": {"type": "number", "exclusiveMinimum": 0},
                "revolutions": {"type": "number", "exclusiveMinimum": 0},
                "clockwise": {"type": "boolean", "default": False}, "reverse": {"type": "boolean", "default": False},
                "start_angle": {"type": "number", "default": 0}, "taper_angle": {"type": "number", "default": 0}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["kind"], "additionalProperties": False}),
        Tool(
            name="wrap",
            description=("Wrap a closed 2D sketch (text or shapes) onto a cylindrical, conical or planar face: type "
                         "emboss (raised), deboss (cut in) or scribe (split lines only), depth."),
            inputSchema={"type": "object", "properties": {
                "sketch": {"type": "string", "description": "sketch name, e.g. 'Sketch2' (get_feature_tree)"}, "face": _MODEL_REF,
                "type": {"type": "string", "enum": ["emboss", "deboss", "scribe"], "default": "emboss"},
                "depth": {"type": "number", "exclusiveMinimum": 0, "default": 1},
                "reverse": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["sketch", "face"], "additionalProperties": False}),
        Tool(
            name="face_edit",
            description=("Direct editing of faces (also on imported bodies without history): action 'delete' removes "
                         "faces (patch closes the gap from the neighbours, fill fills it, none leaves a surface); "
                         "'offset' moves faces along their normals by distance (negative = inwards); 'translate' moves "
                         "faces by [dx, dy, dz] - e.g. stretch a bought STEP part; 'replace' puts the surface body picked in "
                         "targets in place of faces."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["delete", "offset", "translate", "replace"]},
                "targets": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": "replace: faces of the replacement surface body"},
                "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "distance": {"type": "number"}, "translate": _PT3,
                "patch": {"type": "string", "enum": ["patch", "fill", "fill_tangent", "none"], "default": "patch"},
                "reverse": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action", "faces"], "additionalProperties": False}),
        Tool(
            name="surface",
            description=(
                "Surface modelling, one `kind` per call (sketch names from get_feature_tree; faces/edges as "
                "{\"face\": [x, y, z]}):\n"
                "- extrude: sketch (open or closed), depth, both_directions, reverse.\n"
                "- revolve: sketch with a centreline, angle (deg).\n"
                "- loft: profiles (sketch names in order). boundary: profiles (direction 1, 2-3 sketches) and optional "
                "profiles2 (direction 2, touching them). sweep: sketch (profile) + path.\n"
                "- planar: a closed sketch, or edges forming a closed loop.\n"
                "- offset: faces, distance (0 = copy), reverse.\n"
                "- fill: edges bounding a gap (patch), form_solid, merge.\n"
                "- ruled: edges, distance, reverse; side 'normal' tries a surface normal to the face first (default: "
                "tangent).\n"
                "- knit: faces of the surfaces to join; form_solid=true for a closed volume.\n"
                "- trim: sketch = the trim line in a sketch facing the surface, faces = the surface face(s), "
                "remove = a point on each piece to delete.\n"
                "- extend: edges, distance, linear.\n"
                "- thicken: faces of the surface, thickness, side one/two/both, form_solid (fill an enclosed volume), merge.\n"
                "- cut: faces of a surface (or plane) that cuts the solid; reverse keeps the other side.\n"
                "Results report the feature, solid volume change and surface-body count."),
            inputSchema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["extrude", "revolve", "loft", "sweep", "planar", "offset", "fill",
                                                        "ruled", "knit", "trim", "extend", "thicken", "cut", "boundary"]},
                    "sketch": {"type": "string"}, "path": {"type": "string"},
                    "profiles": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                    "profiles2": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3},
                    "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                    "edges": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                    "remove": {"type": "array", "items": _PT3, "minItems": 1},
                    "depth": {"type": "number", "exclusiveMinimum": 0}, "distance": {"type": "number"},
                    "angle": {"type": "number", "default": 360}, "thickness": {"type": "number", "exclusiveMinimum": 0},
                    "side": {"type": "string", "enum": ["one", "two", "both", "normal", "tangent"], "default": "one"},
                    "both_directions": {"type": "boolean", "default": False}, "reverse": {"type": "boolean", "default": False},
                    "form_solid": {"type": "boolean", "default": False}, "merge": {"type": "boolean", "default": True},
                    "closed": {"type": "boolean", "default": False}, "linear": {"type": "boolean", "default": False},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["kind"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="sheet_metal_edit",
            description=("More sheet-metal features on an existing sheet-metal part: action 'hem' (edges, hem_type "
                         "closed/open/teardrop/rolled/double, position inside/outside, length, gap); 'miter_flange' (sketch = flange profile on a plane normal to the first edge at its end, edges); 'sketched_bend' "
                         "(sketch = one line drawn ON the face - create_sketch face_point -, face = the side that stays "
                         "fixed, angle, radius); 'jog' (same, plus offset); 'convert' a solid to sheet metal (face = fixed "
                         "face, thickness, radius); 'closed_corner' (faces = flange end faces); 'flatten' / 'fold' the "
                         "part (for drawings use export_flat_pattern_dxf); 'corner_relief' cuts a relief at every corner of body "
                         "where two bends meet (relief, size = radius of circular, side of square, slot length; width = obround slot width)"
                         "; 'tab_and_slot' puts tabs on an edge of one body (edges) and matching "
                         "slots in the touching face of another (face): length, count or spacing, height (default: "
                         "through the slotted sheet), clearance, offset_start / offset_end."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["hem", "miter_flange", "sketched_bend", "jog", "convert", "closed_corner", "corner_relief", "tab_and_slot", "flatten", "fold"]},
                "body": {"type": "integer", "minimum": 1, "default": 1},
                "relief": {"type": "string", "enum": ["circular", "square", "tear", "constant_width", "obround", "rectangular"], "default": "circular"},
                "size": {"type": "number", "exclusiveMinimum": 0}, "width": {"type": "number", "exclusiveMinimum": 0},
                "center": {"type": "boolean", "default": False, "description": "corner_relief: centre on the bend lines"},
                "tangent": {"type": "boolean", "default": False},
                "count": {"type": "integer", "minimum": 1, "default": 3}, "spacing": {"type": "number", "exclusiveMinimum": 0},
                "height": {"type": "number", "exclusiveMinimum": 0}, "clearance": {"type": "number", "minimum": 0},
                "offset_start": {"type": "number", "minimum": 0}, "offset_end": {"type": "number", "minimum": 0},
                "edges": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "face": _MODEL_REF, "sketch": {"type": "string"},
                "hem_type": {"type": "string", "enum": ["closed", "open", "teardrop", "rolled", "double"], "default": "closed"},
                "position": {"type": "string", "enum": ["inside", "outside"], "default": "inside"},
                "length": {"type": "number", "exclusiveMinimum": 0, "default": 10},
                "gap": {"type": "number", "minimum": 0, "default": 0.5},
                "angle": {"type": "number", "default": 90}, "radius": {"type": "number", "exclusiveMinimum": 0},
                "offset": {"type": "number", "default": 10}, "thickness": {"type": "number", "exclusiveMinimum": 0},
                "reverse": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="weldment",
            description=("Weldment frames: action 'profiles' lists the profile library (standard -> types; with type: "
                         "its sizes); 'structural_member' sweeps a library profile (standard e.g. iso, type e.g. 'square "
                         "tube', size e.g. '40 x 40 x 4') along the lines of sketch (2D or 3D sketch; segments = 1-based "
                         "subset), corner miter/butt1/butt2/none, angle = profile rotation; 'trim' trims members (bodies, "
                         "1-based) to faces; 'end_cap' closes tube ends (faces, thickness, inward); 'gusset' between two "
                         "member faces (faces, depth, thickness); 'cut_list' returns lengths, angles, descriptions and "
                         "quantities."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["profiles", "structural_member", "trim", "end_cap", "gusset", "cut_list"]},
                "sketch": {"type": "string"}, "segments": {"type": "array", "items": {"type": "integer", "minimum": 1}},
                "standard": {"type": "string", "default": "iso"}, "type": {"type": "string"}, "size": {"type": "string"},
                "angle": {"type": "number", "default": 0},
                "corner": {"type": "string", "enum": ["miter", "butt1", "butt2", "none"], "default": "miter"},
                "bodies": {"type": "array", "items": {"type": "integer", "minimum": 1}}, "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                "thickness": {"type": "number", "exclusiveMinimum": 0, "default": 5},
                "depth": {"type": "number", "exclusiveMinimum": 0, "default": 20},
                "inward": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="mold",
            description=("Mold tools on a part (scale_body for shrinkage first): action 'parting_line' (pull = plane or "
                         "face giving the draw direction, edges = the parting edge loop); 'shutoff' closes through-holes "
                         "(edges = hole loops, or none for automatic); 'parting_surface' radiates from the parting line "
                         "(distance); 'tooling_split' makes core and cavity blocks from a sketch rectangle on a plane at the "
                         "parting surface (distance = block depth up, distance2 = down)."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["parting_line", "shutoff", "parting_surface", "tooling_split"]},
                "pull": _MODEL_REF, "edges": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "sketch": {"type": "string"},
                "distance": {"type": "number", "exclusiveMinimum": 0, "default": 10},
                "distance2": {"type": "number", "exclusiveMinimum": 0}, "angle": {"type": "number", "default": 0},
                "reverse": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="evaluate",
            description=("Evaluate the model: 'geometry_check' (invalid geometry faults, edges under 0.01 mm); "
                         "'draft_analysis' (draft angle of every face against pull [x, y, z], faces under min_draft "
                         "degrees and undercuts - moulding DFM); 'thickness_analysis' (wall thickness at each face by an "
                         "inward ray, faces thinner than min_thickness); 'clearance' (minimum gap between assembly "
                         "components, optionally only the named components); 'section_properties' (area, centroid, "
                         "area moments of planar faces); 'mass_properties' (mass, centre of mass, inertia tensor, "
                         "principal moments and axes)."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["geometry_check", "draft_analysis", "thickness_analysis", "clearance",
                                                     "section_properties", "mass_properties"]},
                "pull": _PT3, "min_draft": {"type": "number", "default": 1.0},
                "min_thickness": {"type": "number", "exclusiveMinimum": 0},
                "max_faces": {"type": "integer", "minimum": 1, "default": 400}, "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                "components": {"type": "array", "items": {"type": "string"}}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="assembly_edit",
            description=("Assembly operations: 'linear_pattern' of components (direction = an edge/axis/face, count, "
                         "spacing; optional direction2/count2/spacing2); 'circular_pattern' (axis = an axis, cylinder or "
                         "circular edge, count, angle = total degrees); 'mirror' components about plane; 'replace' one "
                         "component with new_path (all_instances, mates re-attached where possible); 'cavity' subtracts "
                         "components[1:] (the parts) from components[0] (the mold block), scaled up by shrinkage %. "
                         "components are "
                         "names from list_components."),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["linear_pattern", "circular_pattern", "mirror", "replace", "cavity"]},
                "shrinkage": {"type": "number", "minimum": 0, "description": "cavity: scale-up %"},
                "components": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "direction": _MODEL_REF, "direction2": _MODEL_REF, "axis": _MODEL_REF, "plane": _MODEL_REF,
                "count": {"type": "integer", "minimum": 2, "default": 2}, "spacing": {"type": "number", "exclusiveMinimum": 0},
                "count2": {"type": "integer", "minimum": 1, "default": 1}, "spacing2": {"type": "number", "exclusiveMinimum": 0},
                "angle": {"type": "number", "default": 360}, "equal_spacing": {"type": "boolean", "default": True},
                "reverse": {"type": "boolean", "default": False}, "new_path": {"type": "string"},
                "all_instances": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["action"], "additionalProperties": False}),
        Tool(
            name="advanced_mate",
            description=("Advanced and mechanical mates (add_mate has the standard ones): 'symmetric' (two entities + "
                         "plane); 'width' (width = two faces of the slot/opening, tab = two faces or a cylinder centred "
                         "in it); 'slot' (slot face + pin cylinder); 'screw' (two cylinders, pitch per revolution); "
                         "'hinge' (two cylinders then two faces); 'rack_pinion' (rack linear edge, pinion circular edge, "
                         "diameter); 'linear_coupler' (one face per moving component, ratio [a, b]); 'profile_center' "
                         "(two profile faces); 'lock' (components: two names). "
                         "Entities as {\"face\": [x, y, z]} in assembly coordinates."),
            inputSchema={"type": "object", "properties": {
                "type": {"type": "string", "enum": ["symmetric", "width", "slot", "screw", "hinge", "rack_pinion",
                                                   "linear_coupler", "profile_center", "lock"]},
                "entities": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "plane": _MODEL_REF, "width": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT}, "tab": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                "ratio": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                "pitch": {"type": "number", "exclusiveMinimum": 0}, "diameter": {"type": "number", "exclusiveMinimum": 0},
                "components": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2},
                "reverse": {"type": "boolean", "default": False}, "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}},
                "required": ["type"], "additionalProperties": False}),
        Tool(
            name="drawing_annotate",
            description=(
                "Drawing views and annotations on the active drawing. Positions x, y are sheet mm (origin lower-left). "
                "center / edge / points take sheet [x, y] or MODEL [x, y, z] (converted through `view`).\n"
                "- detail_view: center, radius (model size), x, y, label, scale [num, den].\n"
                "- auxiliary_view: edge = a point on a slanted edge, x, y, label.\n"
                "- broken_out_section: points = closed outline (>= 3), depth.\n"
                "- balloons: auto-balloon the view (assembly views with a BOM).\n"
                "- center_marks: all holes/arcs in the view. centerlines: points on two parallel edges.\n"
                "- note: text, x, y. gtol: symbol (position, flatness, perpendicularity, ...), tolerance "
                "('0.05' or '<MOD-DIAM>0.1<MOD-MMC>'), datums, x, y, optional edge to attach.\n"
                "- datum: edge, label, x, y. surface_finish: roughness ('Ra 1.6'), x, y, optional edge.\n"
                "- weld_symbol: edge (the joint), x, y, symbol (fillet, butt, square_butt, v_butt, bevel_butt, u_butt, j_butt, "
                "backing, plug, spot, seam), size ('a5'), length, both_sides, all_around, field_weld, text (process/tail).\n"
                "- sheet_scale: scale [num, den].\n"
                "- hole_table: edge = the datum origin vertex, points = a point on the face the holes go through, x, y.\n"
                "- cut_list_table (weldment views), revision_table: x, y; optional template."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["detail_view", "auxiliary_view", "broken_out_section", "balloons",
                                                          "center_marks", "centerlines", "note", "gtol", "datum",
                                                          "surface_finish", "weld_symbol", "sheet_scale", "hole_table", "cut_list_table",
                                                          "revision_table"]},
                    "view": {"type": "string", "description": "Drawing view name (default: the first view)"},
                    "x": {"type": "number"}, "y": {"type": "number"},
                    "center": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
                    "edge": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3},
                    "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 3}},
                    "radius": {"type": "number", "exclusiveMinimum": 0},
                    "scale": {"type": "array", "items": {"type": "number", "exclusiveMinimum": 0}, "minItems": 2, "maxItems": 2},
                    "label": {"type": "string"}, "text": {"type": "string"},
                    "depth": {"type": "number", "exclusiveMinimum": 0},
                    "symbol": {"type": "string", "default": "position"}, "tolerance": {"type": "string"},
                    "datums": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
                    "roughness": {"type": "string"}, "template": {"type": "string"},
                    "size": {"type": "string"}, "length": {"type": "string"},
                    "both_sides": {"type": "boolean", "default": False}, "all_around": {"type": "boolean", "default": False},
                    "field_weld": {"type": "boolean", "default": False},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="fea_setup",
            description=("More Simulation setup and results for the active (or named) study: 'gravity' (direction "
                         "[x, y, z] world, value m/s^2, default 9.81 along -Y); 'torque' (faces, axis = an axis or the "
                         "cylindrical face, value N*m); 'centrifugal' (axis, rpm); 'remote_load' (faces, point where it acts, "
                         "force [Fx, Fy, Fz] N, moment [Mx, My, Mz] N*m, connection distributed / rigid); 'bearing_load' "
                         "(cylindrical faces, direction across the axis, value N, distribution); 'global_contact' (contact_type bonded / "
                         "no_penetration / free); 'contact_set' between faces and targets (bonded / no_penetration / "
                         "shrink_fit / free); results: 'frequencies' (natural frequencies of a run frequency study, Hz "
                         "and rad/s per mode) and 'buckling_factors' (load factors of a run buckling study; < 1 buckles)."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["gravity", "torque", "centrifugal", "remote_load", "bearing_load", "global_contact", "contact_set",
                                                          "frequencies", "buckling_factors"]},
                    "direction": _PT3, "value": {"type": "number"},
                    "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                    "targets": {"type": "array", "items": _MODEL_REF, "minItems": 1},
                    "axis": _MODEL_REF,
                    "contact_type": {"type": "string", "enum": ["bonded", "no_penetration", "free", "shrink_fit"], "default": "bonded"},
                    "rpm": {"type": "number"}, "study_name": {"type": "string"},
                    "point": _PT3, "force": _PT3, "moment": _PT3,
                    "connection": {"type": "string", "enum": ["distributed", "rigid"], "default": "distributed"},
                    "distribution": {"type": "string", "enum": ["sinusoidal", "parabolic"], "default": "sinusoidal"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="motion_study",
            description=("Motion studies in the active assembly: 'create' (name, study_type animation / basic_motion / "
                         "motion_analysis - the last needs load_addin motion -, duration s); 'add_motor' (motor rotary / "
                         "linear, location = a cylindrical face or circular edge (rotary) or a face/edge (linear), "
                         "speed rpm or mm/s, optional direction and relative_to component); 'mate_keyframe' (animation: relative_to = a distance/angle mate, "
                         "time s, speed = the mate value then); 'rotate_model' (axis x/y/z, "
                         "revolutions, duration) and 'explode' (needs an exploded view) animations; 'calculate'; "
                         "'frames' saves frame_count PNG frames of the study to the folder filepath; 'list'. SOLIDWORKS "
                         "Visualize imports the motion study from the saved assembly."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["create", "list", "add_motor", "mate_keyframe", "rotate_model", "explode", "calculate", "frames"]},
                    "time": {"type": "number", "minimum": 0, "description": "mate_keyframe: key time (s)"},
                    "name": {"type": "string"},
                    "study_type": {"type": "string", "enum": ["animation", "basic_motion", "motion_analysis"], "default": "animation"},
                    "duration": {"type": "number", "exclusiveMinimum": 0},
                    "motor": {"type": "string", "enum": ["rotary", "linear"], "default": "rotary"},
                    "location": _MODEL_REF, "direction": _MODEL_REF, "relative_to": {"type": "string"},
                    "speed": {"type": "number"},
                    "axis": {"type": "string", "enum": ["x", "y", "z"], "default": "y"},
                    "revolutions": {"type": "integer", "minimum": 1, "default": 1},
                    "frame_count": {"type": "integer", "minimum": 2, "maximum": 600, "default": 24},
                    "filepath": {"type": "string"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="sustainability",
            description=("Life cycle assessment (SOLIDWORKS Sustainability) of the active part, which must be saved and the "
                         "only open document. 'status'; 'list_options' (classes, regions; material_class or query lists "
                         "materials with their processes and default energy use); 'get_inputs'; 'set_inputs' (inputs: only "
                         "the ones to change; checked, read back, returns the new results; a new material or process "
                         "resets energy, scrap and recycled content to its defaults, a new region resets transport, unless "
                         "given in the same call); 'results' (recalculates; carbon, energy, air acidification and water eutrophication "
                         "per life cycle stage); 'save_report' (filepath .docx - Word must be closed -, .csv or .xml). "
                         "Energy use is per kg of part, whatever the document units. Inputs are stored in the part: save it. "
                         "For several parts, save and close each one before opening the next: SolidWorks crashed when a second "
                         "document was opened after an assessment."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "list_options", "get_inputs", "set_inputs", "results", "save_report"]},
                    "inputs": {
                        "type": "object",
                        "description": "set_inputs: the values to change",
                        "properties": {
                            "material_class": {"type": "string", "description": "e.g. 'Plastics'; only needed when the name is in several classes"},
                            "material_name": {"type": "string", "description": "As in list_options, e.g. 'ABS'. Does not change the part's SolidWorks material (set_material)"},
                            "recycled_content_pct": {"type": "number", "minimum": 0, "maximum": 100, "description": "Only some materials allow it"},
                            "process": {"type": "string", "description": "e.g. 'injection_mold', 'extrusion', 'milled', 'sheet'; must exist for the material"},
                            "manufacturing_region": {"type": "string", "enum": ["north_america", "europe", "asia", "japan", "south_america", "australia", "india"]},
                            "electricity_kwh_per_kg": {"type": "number", "minimum": 0},
                            "natural_gas_btu_per_kg": {"type": "number", "minimum": 0},
                            "scrap_rate_pct": {"type": "number", "minimum": 0, "maximum": 100},
                            "paint": {"type": "string", "enum": ["none", "water_based", "solvent_based"]},
                            "built_to_last": {"type": "number", "exclusiveMinimum": 0, "description": "Life of the part"},
                            "built_to_last_unit": {"type": "string", "enum": ["year", "month", "day", "hour"]},
                            "duration_of_use": {"type": "number", "exclusiveMinimum": 0, "description": "Assessed period; duration_of_use / built_to_last = number of parts counted"},
                            "duration_of_use_unit": {"type": "string", "enum": ["year", "month", "day", "hour"]},
                            "use_region": {"type": "string", "enum": ["north_america", "europe", "asia", "japan", "south_america", "australia", "india"]},
                            "transport_km": {"type": "object", "description": "Omitted modes are 0",
                                             "properties": {m: {"type": "number", "minimum": 0} for m in ("train", "truck", "boat", "plane")},
                                             "additionalProperties": False},
                            "end_of_life_pct": {"type": "object", "description": "Must add up to 100; omitted ones are 0",
                                                "properties": {m: {"type": "number", "minimum": 0, "maximum": 100} for m in ("recycled", "incinerated", "landfill")},
                                                "additionalProperties": False}
                        },
                        "additionalProperties": False
                    },
                    "material_class": {"type": "string", "description": "list_options: materials of this class"},
                    "query": {"type": "string", "description": "list_options: materials whose name contains this"},
                    "filepath": {"type": "string", "description": "save_report: file to write; the extension sets the type"},
                    "report_type": {"type": "string", "enum": ["docx", "csv", "xml"], "default": "docx", "description": "save_report: used when filepath has no extension"},
                    "overwrite": {"type": "boolean", "default": False}
                },
                "required": ["action"],
                "additionalProperties": False
            }
        ),
        Tool(
            name="cam",
            description=("SOLIDWORKS CAM on the active part (the add-in loads by itself). 'status' lists machine, stock, "
                         "post, features and operations with tools and times; 'extract_features' recognises holes, pockets, "
                         "slots...; 'operation_plan' picks operations and tools (regenerate=true replaces existing ones); "
                         "'toolpaths'; 'run' = these three; 'post' writes the NC program to filepath. Machine, stock and post "
                         "are the ones set in SOLIDWORKS CAM: tell the user which were used."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "extract_features", "operation_plan", "toolpaths", "run", "post"]},
                    "regenerate": {"type": "boolean", "default": False},
                    "filepath": {"type": "string", "description": "post: NC file to write"},
                    "overwrite": {"type": "boolean", "default": False}
                },
                "required": ["action"], "additionalProperties": False
            }
        ),
        Tool(
            name="flow_simulation",
            description=("SOLIDWORKS Flow Simulation, internal flow of water or air in the active, saved model. Order: "
                         "create_project (name, fluid) -> add_condition per opening (condition, value in SI, faces = inner face "
                         "of its lid) -> add_goal (parameter, faces) -> optional settings (mesh_level 1 coarse to 7 fine, "
                         "max_iterations, gravity [x, y, z] m/s2) -> run -> results (goal values in SI). The flow space must be "
                         "closed: every opening needs a solid lid. 'delete' removes a condition or goal by name; 'status' "
                         "lists them. Without value a pressure condition is atmospheric."),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "create_project", "add_condition", "add_goal", "delete", "settings", "run", "results"]},
                    "name": {"type": "string"},
                    "fluid": {"type": "string", "enum": ["water", "air"], "default": "water"},
                    "condition": {"type": "string", "enum": ["inlet_velocity", "inlet_volume_flow", "inlet_mass_flow", "outlet_velocity", "outlet_volume_flow", "outlet_mass_flow", "static_pressure", "total_pressure", "environment_pressure"]},
                    "value": {"type": "number", "description": "m/s, m^3/s, kg/s or Pa (absolute)"},
                    "temperature_c": {"type": "number", "description": "temperature of the incoming fluid"},
                    "faces": {"type": "array", "items": _MODEL_REF, "minItems": 1, "description": _MODEL_REF_HINT},
                    "parameter": {"type": "string", "enum": ["static_pressure", "total_pressure", "dynamic_pressure", "temperature", "density", "mass_flow", "volume_flow", "velocity", "force", "force_x", "force_y", "force_z", "shear_force", "heat_transfer_rate"]},
                    "calculate": {"type": "string", "enum": ["min", "max", "average", "bulk_average"], "default": "average"},
                    "mesh_level": {"type": "integer", "minimum": 1, "maximum": 7},
                    "max_iterations": {"type": "integer", "minimum": 1},
                    "gravity": _PT3,
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"]}
                },
                "required": ["action"], "additionalProperties": False
            }
        ),
        Tool(
            name="create_reference_plane",
            description=("Create a reference plane. mode 'offset': parallel to a plane/planar face at distance (flip for "
                         "the other side); 'angle': through an edge/axis (2nd reference) at angle degrees to a plane/face "
                         "(1st); 'midplane': midway between two parallel planes/faces; 'three_point': through three "
                         "vertices; 'perpendicular': normal to an edge (1st) through a vertex on it (2nd). Returns "
                         "feature_name, origin_mm and normal; sketch on it with create_sketch {plane_name: <feature_name>}."),
            inputSchema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["offset", "angle", "midplane", "three_point", "perpendicular"],
                             "default": "offset"},
                    "references": {"type": "array", "items": _MODEL_REF, "minItems": 1, "maxItems": 3,
                                   "description": _MODEL_REF_HINT},
                    "distance": {"type": "number", "default": 0.0, "description": "mode offset: distance"},
                    "angle": {"type": "number", "default": 0.0, "description": "mode angle: degrees"},
                    "flip": {"type": "boolean", "default": False, "description": "Put the plane on the other side"},
                    "name": {"type": "string", "description": "Optional feature name"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": _LENGTH_UNIT_HINT},
                },
                "required": ["references"],
                "additionalProperties": False,
            }
        ),
        Tool(
            name="scale_body",
            description=("Scale solid bodies with a Scale feature: `scale` for all axes, or scale_x/scale_y/scale_z, about "
                         "the model origin or each body's centroid. For mold shrinkage compensation use 1 + shrinkage "
                         "(1.015 for 1.5 %). Default: every solid body. Returns the box before/after and the measured ratio."),
            inputSchema={
                "type": "object",
                "properties": {
                    "scale": {"type": "number", "exclusiveMinimum": 0, "description": "Uniform factor"},
                    "scale_x": {"type": "number", "exclusiveMinimum": 0},
                    "scale_y": {"type": "number", "exclusiveMinimum": 0},
                    "scale_z": {"type": "number", "exclusiveMinimum": 0},
                    "about": {"type": "string", "enum": ["origin", "centroid"], "default": "origin"},
                    "bodies": {"type": "array", "items": {"type": "string"}, "description": "Body names (list_topology kind='bodies')"},
                },
                "required": [],
            }
        ),
        Tool(
            name="measure_entities",
            description=("Measure one or two model entities with SolidWorks Measure: minimum distance, centre distance, "
                         "normal distance, dX/dY/dZ, angle, and for a single entity its length, area, diameter or "
                         "radius. Without entities it measures the current selection."),
            inputSchema={
                "type": "object",
                "properties": {
                    "entities": {"type": "array", "items": _MODEL_REF, "minItems": 1, "maxItems": 2,
                                 "description": _MODEL_REF_HINT},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": _LENGTH_UNIT_HINT},
                },
                "required": [],
                "additionalProperties": False,
            }
        ),
        Tool(
            name="export_flat_pattern_dxf",
            description=("Export the flat pattern of the active (saved) sheet-metal part to DXF or DWG for laser/plasma "
                         "cutting (IPartDoc.ExportToDWG2), with bend lines by default. Returns the flat size read "
                         "from the file."),
            inputSchema={
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Output .dxf or .dwg path"},
                    "bend_lines": {"type": "boolean", "default": True},
                    "sketches": {"type": "boolean", "default": False, "description": "Include sketches"},
                    "forming_tools": {"type": "boolean", "default": False},
                },
                "required": ["filepath"],
                "additionalProperties": False,
            }
        ),

        # Utility Tools
        Tool(
            name="set_units",
            description="Set default unit for dimensions.",
            inputSchema={
                "type": "object",
                "properties": {
                    "unit": {
                        "type": "string",
                        "enum": ["mm", "inch", "m", "cm"],
                        "description": "Default unit"
                    }
                },
                "required": ["unit"]
            }
        ),
        Tool(
            name="execute_code",
            description=(
                "Run custom code in the live SolidWorks session when no tool fits. python: persistent namespace with "
                "`sw`, `doc`, `automation`, `FinalAnswer(value)`. csharp (.NET runner): Roslyn cell with `swApp`, "
                "`FinalAnswer`, `Print`, `SharedPath`, `WorkPath` and COM cast repair. csharp_macro: a full "
                "`public class DynamicClass { public static object Execute(...) }`. LOCKED by default: ask the user, "
                "and only after they agree in chat re-invoke with user_confirmed_risks=true."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "language": {"type": "string", "enum": ["python", "csharp", "csharp_macro"], "description": "Language / execution mode"},
                    "code": {"type": "string", "description": "Source code to execute"},
                    "user_confirmed_risks": {
                        "type": "boolean",
                        "default": False,
                        "description": "Set true only after the human user has explicitly agreed in chat to arbitrary code execution."
                    },
                    "reset_session": {"type": "boolean", "default": False, "description": "python, csharp: clear the persistent session before running"},
                    "read_only": {
                        "type": "boolean",
                        "default": False,
                        "description": "python: roll back and fail if volume or feature count changed. C#: refuse to run code that static analysis classifies as mutating."
                    },
                    "auto_transaction": {"type": "boolean", "default": True, "description": "python: undo the script's changes if it raises"},
                    "parameters": {"type": "array", "items": {}, "description": "csharp_macro: arguments passed to DynamicClass.Execute"},
                    "timeout_ms": {"type": "integer", "default": 120000, "description": "C#: maximum execution time in milliseconds"}
                },
                "required": ["language", "code"]
            }
        ),
        
        # Inspection, Verification & Viewport Tools (Phase 2)
        Tool(
            name="inspect_model",
            description=(
                "Inspect active model geometry: body count, bounding box (dx, dy, dz), volume, surface area, center of mass, and rebuild status. "
                "Assemblies with more than 1500 bodies report volume as the fast sum of component bodies, without centre of mass. "
                "Set mass_properties=false to skip volume, area and centre of mass entirely (fastest on very large assemblies)."
            ),
            inputSchema={"type": "object", "properties": {
                "mass_properties": {"type": "boolean", "default": True, "description": "Compute volume, area and centre of mass (default true)."}
            }, "required": []}
        ),
        Tool(
            name="verify_model",
            description="Automated model verification: checks rebuild clean state, solid bodies, and asserts bounding box dimensions against expected tolerances.",
            inputSchema={
                "type": "object",
                "properties": {
                    "expected_dx": {"type": "number", "description": "Expected length along X in mm"},
                    "expected_dy": {"type": "number", "description": "Expected length along Y in mm"},
                    "expected_dz": {"type": "number", "description": "Expected length along Z in mm"},
                    "expected_bodies": {"type": "integer", "default": 1, "description": "Expected solid body count"},
                    "tolerance_mm": {"type": "number", "default": 0.2, "description": "Permitted deviation in mm"}
                },
                "required": []
            }
        ),
        Tool(
            name="select",
            description=(
                "Select model entities. Choose the method with `by`: "
                "'name' - a named plane, feature or body (name), or planar faces by `direction`; "
                "'point' - the entity under a 3D `point`; "
                "'geometry' - faces/edges/vertices matching filters (surface_type, normal, radius, curve_type, length, midpoint, point, bbox); "
                "'centroid' - the face whose centroid, or edge whose midpoint, is at x/y/z in mm (indices come from list_topology); "
                "'path' - a topology path such as 'Boss-Extrude1/Face[0]/Edge[2]' (.NET runner). "
                "Prefer 'geometry' when you can describe the entity and 'centroid' when you have coordinates from list_topology."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "by": {"type": "string", "enum": ["name", "point", "geometry", "centroid", "path"], "description": "Selection method"},
                    "target_type": {
                        "type": "string",
                        "enum": ["plane", "feature", "face", "edge", "vertex", "body"],
                        "default": "face",
                        "description": "Entity category (geometry: face/edge/vertex; centroid: face/edge)"
                    },
                    "name": {"type": "string", "description": "name: entity name (e.g. 'Front Plane', 'Boss-Extrude1')"},
                    "direction": {"type": "string", "enum": ["top", "bottom", "front", "back", "left", "right"], "description": "name/point: planar face normal direction"},
                    "point": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "point: a point on the entity. geometry: the vertex location [x, y, z]"},
                    "path": {"type": "string", "description": "path: slash-delimited topology path"},
                    "component": {"type": "string", "description": "geometry, assemblies only: limit the search to this component (e.g. 'pin-1'); coordinates and normals are in assembly space"},
                    "x": {"type": "number", "description": "centroid: expected X in mm (omit to ignore)"},
                    "y": {"type": "number", "description": "centroid: expected Y in mm (omit to ignore)"},
                    "z": {"type": "number", "description": "centroid: expected Z in mm (omit to ignore)"},
                    "tolerance": {"type": "number", "default": 0.5, "description": "centroid: coordinate tolerance in mm"},
                    "body_index": {"type": "integer", "default": 1, "minimum": 1, "description": "centroid: 1-based solid body index"},
                    "min_area": {"type": "number", "default": 10.0, "description": "centroid: minimum face area in mm^2"},
                    "locate_only": {"type": "boolean", "default": False, "description": "centroid: return the 1-based index without selecting"},
                    "surface_type": {
                        "type": "string",
                        "enum": ["plane", "cylinder", "cone", "sphere", "torus", "bspline"],
                        "description": "geometry/centroid: surface type of the face (centroid defaults to plane)"
                    },
                    "normal": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: outward normal [nx, ny, nz] of PLANAR faces (curved faces never match; use axis for cylinders)"},
                    "axis": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: axis direction [ax, ay, az] of cylindrical/conical faces, either sense (e.g. [0, 1, 0] for vertical holes). Each matched cylinder reports radius_mm, axis, axis_point_mm (the hole/boss centre on the axis) and span_along_axis_mm"},
                    "normal_tolerance": {"type": "number", "default": 0.05, "description": "geometry: tolerance for normal/axis matching"},
                    "radius": {"type": "number", "description": "geometry: radius of cylindrical/spherical faces or circular edges"},
                    "radius_tolerance": {"type": "number", "default": 0.05, "description": "geometry: tolerance for radius matching"},
                    "point_on_surface": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: a point that must lie on the face [x, y, z]"},
                    "curve_type": {"type": "string", "enum": ["line", "circle", "arc", "bspline"], "description": "geometry: edge curve type"},
                    "length": {"type": "number", "description": "geometry: edge length"},
                    "length_tolerance": {"type": "number", "default": 0.1, "description": "geometry: tolerance for edge length matching"},
                    "midpoint": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: edge midpoint [x, y, z]"},
                    "bbox_min": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: bounding box minimum [xmin, ymin, zmin]"},
                    "bbox_max": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "geometry: bounding box maximum [xmax, ymax, zmax]"},
                    "max_results": {"type": "integer", "default": 200, "minimum": 1, "description": "geometry: stop after this many matches (result says PARTIAL)"},
                    "time_budget_s": {"type": "number", "default": 40.0, "description": "geometry: stop scanning after this many seconds and return the partial result (the call itself is allowed time_budget_s + 30 s); on large assemblies pass component, bbox or point to prune"},
                    "mark": {"type": "integer", "default": 0, "description": "Selection mark"},
                    "append": {"type": "boolean", "default": False, "description": "Add to the current selection instead of replacing it"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": "Unit for name/point/geometry coordinates"}
                },
                "required": ["by"]
            }
        ),
        Tool(
            name="capture_viewport",
            description=(
                "Save an image of the model. mode='view': one named view (*Isometric, *Front, *Top, *Right, *Back, *Left, "
                "*Bottom or a custom view) to PNG/JPG. mode='overview' (.NET runner): a stitched seven-view sheet plus up to "
                "four zoomed detail crops. mode='showcase': set display style and an explicit camera, then capture."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["view", "overview", "showcase"], "default": "view", "description": "Capture mode"},
                    "filepath": {"type": "string", "description": "view/showcase: output image path (optional)"},
                    "view_name": {"type": "string", "default": "*Isometric", "description": "view: named view orientation; 'current' keeps the present camera"},
                    "save_dir": {"type": "string", "description": "overview: directory for overview_<ts>.png and detail_<ts>.png"},
                    "eye_mm": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "showcase: camera eye position [x, y, z] in mm"},
                    "target_mm": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "showcase: camera target point [x, y, z] in mm"},
                    "up_vec": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "showcase: camera up vector [ux, uy, uz]"},
                    "display_style": {
                        "type": "string",
                        "enum": ["shaded_with_edges", "realistic", "shaded", "wireframe", "hidden_lines_removed"],
                        "default": "shaded_with_edges",
                        "description": "showcase: viewport rendering style"
                    },
                    "section_plane": {"type": "string", "description": "view/showcase: cut the model with a section view on this plane (Front/Top/Right or a reference plane name) for the picture; removed afterwards"},
                    "section_offset": {"type": "number", "default": 0, "description": "section_plane: offset (mm) along the plane normal"},
                    "section_reverse": {"type": "boolean", "default": False, "description": "section_plane: keep the other side"}
                },
                "required": []
            }
        ),
        Tool(
            name="show_interactive_studio",
            description=(
                "Open the interactive studio for the active model: an MCP App with dimension sliders and a live "
                "viewport, shown inline by clients that support MCP Apps (Claude, Codex, Antigravity, ...). "
                "Slider moves rebuild the model in SolidWorks. In clients without MCP Apps, use set_dimension."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "view_name": {
                        "type": "string",
                        "default": "*Isometric",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "Initial view orientation for viewport preview"
                    },
                    "feature_labels": {
                        "type": "object",
                        "description": "Optional mapping of feature names to friendly labels (e.g. {'Boss-Extrude1': 'Hex Head', 'Boss-Extrude2': 'Shaft Body'})"
                    },
                    "dimension_labels": {
                        "type": "object",
                        "description": "Optional mapping of dimension names to friendly labels (e.g. {'D1@Boss-Extrude1@Part1.Part': 'Head Thickness'})"
                    },
                    "feature_filter": {
                        "type": "string",
                        "description": "Optional feature name filter (e.g. 'Sketch1' or 'Boss-Extrude1')"
                    }
                },
                "required": []
            },
            meta={
                "ui": {
                    "resourceUri": "ui://solidworks/studio.html"
                }
            }
        ),

        Tool(
            name="studio_action",
            description=(
                "Internal to the interactive studio view: applies one user action (slider move, view change, reset) "
                "and returns the updated studio state. Not for direct use; change dimensions with set_dimension instead."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set_dimension", "capture", "reset"],
                        "description": "set_dimension: move one slider; capture: refresh the viewport image; reset: restore original values"
                    },
                    "key": {"type": "string", "description": "Studio dimension key (d0, d1, ...) for set_dimension"},
                    "value": {"type": "number", "description": "New value in the dimension's units, for set_dimension"},
                    "view": {
                        "type": "string",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "View orientation for the refreshed viewport image"
                    }
                },
                "required": ["action"]
            },
            meta={
                "ui": {
                    "resourceUri": "ui://solidworks/studio.html",
                    # Callable by the studio view only; hidden from the model.
                    "visibility": ["app"]
                }
            }
        ),

        # Assembly Tools (Phase 3)
        Tool(
            name="add_component",
            description=(
                "Insert a component (part or subassembly) into the active assembly with its ORIGIN at (x, y, z), "
                "optionally rotated and fixed. For parts modelled in assembly/global coordinates use x=y=z=0 with "
                "fixed=true. A STEP/IGES/Parasolid path (.step/.stp/.igs/.x_t ...) is imported once and a native "
                ".SLDPRT/.SLDASM copy with the same name is saved next to it and reused on later calls (large "
                "files can take minutes the first time). The result reports the origin, axes, fixed state and "
                "the space the component occupies in the assembly."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "component_path": {"type": "string", "description": "Path to the component: .SLDPRT/.SLDASM, or a STEP/IGES/Parasolid file"},
                    "x": {"type": "number", "default": 0.0, "description": "X of the component origin in the assembly"},
                    "y": {"type": "number", "default": 0.0, "description": "Y of the component origin in the assembly"},
                    "z": {"type": "number", "default": 0.0, "description": "Z of the component origin in the assembly"},
                    "rotation_deg": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                                     "description": "[rx, ry, rz] degrees: rotate about the assembly X axis, then Y, then Z, through the component origin (right-hand rule)"},
                    "fixed": {"type": "boolean", "description": "true = fix the component in place, false = leave it floating (for mates). Omitted: SolidWorks default (first component fixed), or fixed when rotation_deg is given"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"}
                },
                "required": ["component_path"]
            }
        ),
        Tool(
            name="add_mate",
            description=(
                "Assembly mate between two entities: name them (entity1/entity2 + comp1/comp2), or select exactly two "
                "faces/edges first (select by='geometry' with component=..., the second with append=true) and pass "
                "use_selection=true. Gear: one cylindrical face or circular edge per gear and gear_ratio=[teeth_1, "
                "teeth_2] ([20, 40]: gear 1 turns 2x as fast; flip reverses). Angle with min_limit/max_limit = limit mate."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "mate_type": {
                        "type": "string",
                        "enum": ["coincident", "concentric", "perpendicular", "parallel", "tangent", "distance", "angle", "gear"],
                        "description": "Mate type"
                    },
                    "gear_ratio": {
                        "type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
                        "description": "Gear mate only: [value for entity 1, value for entity 2] — tooth counts or pitch diameters (e.g. [20, 40])"
                    },
                    "use_selection": {"type": "boolean", "default": False, "description": "Mate the two currently selected entities instead of entity1/entity2"},
                    "entity1": {"type": "string", "description": "First entity/plane/face name (e.g. 'Top Plane')"},
                    "entity2": {"type": "string", "description": "Second entity/plane/face name"},
                    "comp1": {"type": "string", "description": "Optional component name for entity1 (e.g. 'part-1')"},
                    "comp2": {"type": "string", "description": "Optional component name for entity2 (e.g. 'part-2')"},
                    "align": {"type": "integer", "default": 0, "enum": [0, 1, 2], "description": "Alignment: 0=Aligned, 1=Anti-aligned, 2=Closest"},
                    "flip": {"type": "boolean", "default": False, "description": "Flip dimension direction"},
                    "distance": {"type": "number", "default": 0.0, "description": "Distance value (for distance mate)"},
                    "angle": {"type": "number", "default": 0.0, "description": "Angle in degrees (for angle mate)"},
                    "min_limit": {"type": "number", "description": "Optional minimum limit for LimitDistance or LimitAngle mate"},
                    "max_limit": {"type": "number", "description": "Optional maximum limit for LimitDistance or LimitAngle mate"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Distance unit"}
                },
                "required": ["mate_type"]
            }
        ),
        Tool(
            name="check_interference",
            description="Check for geometric interference/collisions between components in the active assembly.",
            inputSchema={
                "type": "object",
                "properties": {
                    "treat_coincidence_as_interference": {
                        "type": "boolean",
                        "default": False,
                        "description": "Treat coincident faces as interference"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="list_components",
            description=("List all components in the active assembly with suppression, fixity, and paths. "
                         "include_transforms=true adds each component's origin_mm, axes and rotation_deg in the "
                         "top-level assembly (nested components too), ready to pass to add_component."),
            inputSchema={"type": "object", "properties": {
                "include_transforms": {"type": "boolean", "default": False,
                                       "description": "Add origin_mm, axes and rotation_deg (add_component convention) per component"}},
                "required": []}
        ),

        # Drawing Tools (Phase 3)
        Tool(
            name="create_drawing_from_model",
            description=("Create a new drawing and insert an initial model view. The result's view_name / "
                         "created_view_name is the drawing view's own name (e.g. 'Drawing View1'), which "
                         "add_drawing_view and create_section_view take as parent_view."),
            inputSchema={
                "type": "object",
                "properties": {
                    "model_path": {"type": "string", "description": "Optional model path (defaults to active document)"},
                    "view_name": {"type": "string", "default": "*Isometric", "description": "Model orientation to insert (*Front, *Top, *Right, *Isometric, ...)"},
                    "x": {"type": "number", "default": 0.1, "description": "View X position on sheet, in metres unless unit is given"},
                    "y": {"type": "number", "default": 0.1, "description": "View Y position on sheet, in metres unless unit is given"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": "Unit of x/y. Omit for metres."},
                    "paper_size": {"type": "string", "enum": ["A4", "A3", "A2", "A1", "Letter"], "description": "Sheet size; omit to keep the drawing template's sheet"}
                },
                "required": []
            }
        ),
        Tool(
            name="add_drawing_view",
            description=("Add a view to the active drawing sheet. view_type 'projected' (default): an orthographic view "
                         "projected from parent_view; its direction follows from where it is placed (right of the parent "
                         "= right view, above = top view in third-angle; keep it straight beside the parent). view_type "
                         "'model': a named orientation (*Top, *Right, *Isometric, ...) of the model in parent_view or "
                         "model_path. Returns created_view_name."),
            inputSchema={
                "type": "object",
                "properties": {
                    "view_type": {"type": "string", "enum": ["projected", "model"], "default": "projected", "description": "Projected from a parent view, or a named model view"},
                    "parent_view": {"type": "string", "description": "Drawing view name, e.g. 'Drawing View1' (default: first view on the sheet)"},
                    "orientation": {"type": "string", "default": "*Isometric", "description": "view_type 'model': named orientation"},
                    "x": {"type": "number", "default": 250.0, "description": "View centre X on the sheet"},
                    "y": {"type": "number", "default": 150.0, "description": "View centre Y on the sheet"},
                    "model_path": {"type": "string", "description": "view_type 'model': model file (default: the parent view's model)"},
                    "unit": {"type": "string", "enum": ["mm", "inch", "m", "cm"], "description": _LENGTH_UNIT_HINT}
                },
                "required": []
            }
        ),
        Tool(
            name="export_drawing",
            description="Export the active drawing document to PDF, DXF, DWG, PNG, or JPG.",
            inputSchema={
                "type": "object",
                "properties": {
                    "filepath": {"type": "string", "description": "Destination file path"},
                    "format": {
                        "type": "string",
                        "default": "pdf",
                        "enum": ["pdf", "dxf", "dwg", "png", "jpg"],
                        "description": "Export format"
                    }
                },
                "required": ["filepath"]
            }
        ),
        Tool(
            name="import_model_items",
            description="Import model dimensions and annotations into drawing views (IDrawingDoc.InsertModelAnnotations3).",
            inputSchema={
                "type": "object",
                "properties": {
                    "option": {"type": "integer", "default": 1, "description": "1=All views, 2=Selected view"},
                    "types": {"type": "integer", "default": 1, "description": "1=Dimensions, 2=Notes, 4=Surface finish"},
                    "all_views": {"type": "boolean", "default": True, "description": "Import into all views"},
                    "duplicate_dims": {"type": "boolean", "default": False, "description": "Allow duplicate dimensions"},
                    "hidden_feature_dims": {"type": "boolean", "default": False, "description": "Include hidden feature dimensions"},
                    "use_placement_in_sketch": {"type": "boolean", "default": True, "description": "Use dimension sketch placement"}
                },
                "required": []
            }
        ),
        Tool(
            name="add_drawing_dimension",
            description="Add a dimension to selected entities on the active drawing sheet (IModelDoc2.AddDimension2).",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "number", "description": "Dimension text placement X on drawing sheet"},
                    "y": {"type": "number", "description": "Dimension text placement Y on drawing sheet"},
                    "z": {"type": "number", "default": 0.0, "description": "Dimension text placement Z"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"}
                },
                "required": ["x", "y"]
            }
        ),
        Tool(
            name="create_section_view",
            description="Create a section view from an active section line sketch in the drawing (IDrawingDoc.CreateSectionViewAt5).",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "number", "description": "Section view placement X on sheet"},
                    "y": {"type": "number", "description": "Section view placement Y on sheet"},
                    "section_label": {"type": "string", "default": "A", "description": "Section label (e.g. 'A', 'B')"},
                    "options": {"type": "integer", "default": 32, "description": "Section view options bitmask (default 32: swCreateSectionView_NotAligned)"},
                    "line_x1": {"type": "number", "description": "Optional section line start X coordinate"},
                    "line_y1": {"type": "number", "description": "Optional section line start Y coordinate"},
                    "line_x2": {"type": "number", "description": "Optional section line end X coordinate"},
                    "line_y2": {"type": "number", "description": "Optional section line end Y coordinate"},
                    "parent_view": {"type": "string", "description": "Optional parent drawing view name"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"}
                },
                "required": ["x", "y"]
            }
        ),
        Tool(
            name="insert_bom_table",
            description="Insert a Bill of Materials (BOM) table into the active drawing view (IView.InsertBomTable4 / InsertBomTable3).",
            inputSchema={
                "type": "object",
                "properties": {
                    "template_path": {"type": "string", "description": "Path to BOM table template (.sldbomtbt)"},
                    "x": {"type": "number", "default": 0.0, "description": "Table placement X coordinate"},
                    "y": {"type": "number", "default": 0.0, "description": "Table placement Y coordinate"},
                    "bom_type": {
                        "type": "string",
                        "default": "top_level",
                        "enum": ["top_level", "parts_only", "indented"],
                        "description": "BOM table type"
                    },
                    "anchor_type": {
                        "type": "integer",
                        "default": 1,
                        "description": "Anchor corner: 1=top-left, 2=top-right, 3=bottom-left, 4=bottom-right"
                    },
                    "configuration": {"type": "string", "default": "", "description": "Target configuration name"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"}
                },
                "required": []
            }
        ),

        # Simulation Tools (Phase 4)
        Tool(
            name="create_simulation_study",
            description="Create a new FEA simulation study (static, frequency, buckling, thermal).",
            inputSchema={
                "type": "object",
                "properties": {
                    "study_name": {"type": "string", "default": "StaticStudy", "description": "Name for the study"},
                    "study_type": {
                        "type": "string",
                        "default": "static",
                        "enum": ["static", "frequency", "buckling", "thermal"],
                        "description": "Analysis type"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="set_study_material",
            description="Assign engineering material (e.g. 'AISI 1020', 'Plain Carbon Steel') to model and simulation bodies.",
            inputSchema={
                "type": "object",
                "properties": {
                    "material_name": {"type": "string", "default": "AISI 1020", "description": "Material name"},
                    "database_path": {"type": "string", "description": "Path to .sldmat database file (optional)"},
                    "config_name": {"type": "string", "default": "Default", "description": "Part configuration name"}
                },
                "required": ["material_name"]
            }
        ),
        Tool(
            name="add_study_fixture",
            description="Apply boundary restraint (fixed, immovable, roller, hinge, symmetric) to a face.",
            inputSchema={
                "type": "object",
                "properties": {
                    "fixture_type": {
                        "type": "string",
                        "default": "fixed",
                        "enum": ["fixed", "immovable", "roller", "hinge", "symmetric"],
                        "description": "Type of boundary restraint"
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["top", "bottom", "left", "right", "front", "back"],
                        "description": "Face normal direction filter"
                    },
                    "face_point": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 3,
                        "maxItems": 3,
                        "description": "Face coordinate point [x, y, z]"
                    },
                    "face_name": {"type": "string", "description": "Named face or entity"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"},
                    "study_name": {"type": "string", "description": "Optional study name"}
                },
                "required": []
            }
        ),
        Tool(
            name="add_study_load",
            description="Apply pressure or force load to a face in the simulation study.",
            inputSchema={
                "type": "object",
                "properties": {
                    "load_type": {
                        "type": "string",
                        "default": "pressure",
                        "enum": ["pressure", "force"],
                        "description": "Load type"
                    },
                    "value": {"type": "number", "default": 100000.0, "description": "Load magnitude"},
                    "unit": {
                        "type": "string",
                        "default": "N/m^2",
                        "enum": ["N/m^2", "Pa", "psi", "MPa", "N", "lbf"],
                        "description": "Unit of load"
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["top", "bottom", "left", "right", "front", "back"],
                        "description": "Face normal direction filter"
                    },
                    "face_point": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 3,
                        "maxItems": 3,
                        "description": "Face coordinate point [x, y, z]"
                    },
                    "face_name": {"type": "string", "description": "Named face or entity"},
                    "coord_unit": {"type": "string", "default": "mm", "enum": ["mm", "inch", "m", "cm"], "description": "Coordinate unit"},
                    "study_name": {"type": "string", "description": "Optional study name"}
                },
                "required": ["value"]
            }
        ),
        Tool(
            name="mesh_and_run_simulation",
            description="Mesh the geometry and run the FEA simulation solver synchronously.",
            inputSchema={
                "type": "object",
                "properties": {
                    "element_size_mm": {"type": "number", "default": 2.0, "description": "Element size in mm"},
                    "tolerance_mm": {"type": "number", "default": 0.1, "description": "Mesh tolerance in mm"},
                    "mesher": {"type": "string", "enum": ["standard", "curvature", "blended"], "description": "Mesher; curvature meshers use min/max element size"},
                    "quality": {"type": "string", "enum": ["high", "draft"], "description": "high = 2nd-order elements, draft = 1st-order (much faster)"},
                    "min_element_size_mm": {"type": "number"},
                    "max_element_size_mm": {"type": "number"},
                    "jacobian_check": {"type": "boolean", "description": "false skips the Jacobian check (faster on big models)"},
                    "run": {"type": "boolean", "default": True, "description": "false = mesh only, report element/node counts"},
                    "solver": {"type": "string", "enum": ["automatic", "direct", "iterative"], "description": "Static studies: iterative (FFEPlus) needs the least memory, for big models or a PC short of RAM; default keeps the study's setting"},
                    "result_folder": {"type": "string", "description": "Solver scratch/result folder (GBs on big models); default: the study setting (model folder)"},
                    "save_after": {"type": "boolean", "description": "Save the model after a successful solve so results stay linked if SolidWorks closes (default true)"},
                    "large_displacement": {"type": "boolean", "description": "Static studies: solve in load steps for parts that really bend a lot (slower). Only with supports that hold every body. Omit to keep the study's setting"},
                    "study_name": {"type": "string", "description": "Optional study name"}
                },
                "required": []
            }
        ),
        Tool(
            name="split_faces_at_planes",
            description=(
                "Split the faces of the active part where planes x/y/z = const cross them (intersection split "
                "lines), so a face spanning two thermal zones becomes two faces that can take different loads. "
                "Bodies stay whole. Reports the face count before and after each cut."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "cuts": {"type": "array", "items": {"type": "object", "properties": {
                        "axis": {"type": "string", "enum": ["x", "y", "z"]},
                        "at": {"type": "number", "description": "Plane position in mm"}}, "required": ["axis", "at"]}},
                    "bodies": {"type": "array", "items": {"type": "string"}, "description": "Body-name substrings to split (default all)"}
                },
                "required": ["cuts"]
            }
        ),
        Tool(
            name="apply_thermal_zones",
            description=(
                "Convection on every EXPOSED face of the active multi-body thermal model, zone by zone. A face is "
                "exposed when it does not lie against another body; it goes to the first zone whose region holds "
                "the point probe_mm outside the face, else to `default` (room air), else stays adiabatic and is "
                "listed. Reports area per zone and per body, the contact area and faces split between zones. "
                "dry_run=true only classifies (use it to check the zones before adding loads)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "zones": {"type": "array", "items": {"type": "object", "properties": {
                        "name": {"type": "string"},
                        "h": {"type": "number", "description": "Film coefficient W/m²K"},
                        "t_c": {"type": "number", "description": "Fluid temperature °C"},
                        "region": {"description": "Box {x:[min,max], y:[..], z:[..]} in mm (missing axis = unbounded) or a list of boxes (union)"}},
                        "required": ["h", "t_c", "region"]}},
                    "default": {"type": "object", "description": "{name, h, t_c} for exposed faces in no zone"},
                    "probe_mm": {"type": "number", "default": 2.0},
                    "contact_tol_mm": {"type": "number", "default": 0.05},
                    "exclude_bodies": {"type": "array", "items": {"type": "string"}, "description": "Body-name substrings to skip"},
                    "dry_run": {"type": "boolean", "default": False},
                    "max_samples": {"type": "integer", "default": 8, "description": "Tessellation samples per face"},
                    "study_name": {"type": "string"}
                },
                "required": ["zones"]
            }
        ),
        Tool(
            name="add_thermal_load",
            description=(
                "Thermal boundary condition on a face set of the active thermal-model part (thermal study). "
                "convection: value = h (W/m2K) + bulk_temperature_c; temperature: value = fixed temperature (C); "
                "heat_flux: value = W/m2; heat_power: value = W total; radiation: value = emissivity (0-1) + "
                "bulk_temperature_c = ambient (surface to ambient). Reports the matched face count and area (check it)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "load_type": {"type": "string", "enum": ["convection", "temperature", "heat_flux", "heat_power", "radiation"], "default": "convection"},
                    "faces": {"type": "array", "items": {
                            "type": "object",
                            "description": "Face spec: {point:[x,y,z] mm, body?} | {body, normal:'+X'..'-Z', at?: mm, tol?: mm} | {body, all:true}; optional within:{x:[a,b],y:[a,b],z:[a,b]} (mm, face box centre). body '*' = every body."
                        }},
                    "value": {"type": "number"},
                    "bulk_temperature_c": {"type": "number", "description": "Fluid temperature for convection (C)"},
                    "study_name": {"type": "string"}
                },
                "required": ["load_type", "faces", "value"]
            }
        ),
        Tool(
            name="set_study_body_materials",
            description=(
                "Assign a simulation material per body ({body, material, properties:{KX W/mK, DENS kg/m3, C J/kgK}}; "
                "properties override the library values). Reads back KX/DENS/C of every body and fails if any body has no conductivity."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "assignments": {"type": "array", "items": {"type": "object", "properties": {
                        "body": {"type": "string"}, "material": {"type": "string"},
                        "properties": {"type": "object", "additionalProperties": {"type": "number"}}}}},
                    "study_name": {"type": "string"},
                    "database_path": {"type": "string"}
                },
                "required": ["assignments"]
            }
        ),
        Tool(
            name="toolbox_part",
            description=(
                "SOLIDWORKS Toolbox hardware at a given size, without the Toolbox browser. action 'sizes': the sizes "
                "(and, with size, the options such as Length) in the Toolbox table for a library part. action 'create': "
                "save the library part as a standalone part at that size in output_folder (dimensions from the Toolbox "
                "database, marked not-a-Toolbox-part, Description = the standard designation) and return its path and "
                "box; then insert that file with add_component. An existing file is reused unless overwrite is true."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["sizes", "create"], "default": "create"},
                    "part_path": {"type": "string", "description": "Toolbox library part, e.g. C:/SOLIDWORKS Data/browser/ISO/bolts and screws/hexagon socket head screws/socket button head screw_iso.sldprt"},
                    "size": {"type": "string", "description": "Size as the Toolbox lists it: 'M4', 'ST4.2', 'M4x0.7' (PEM), '3.2' (DIN 6799)"},
                    "options": {"type": "object", "description": "Other choices by Toolbox name, e.g. {\"Length\": 10} or {\"Minimum Sheet Thickness\": 1.0}; unspecified ones take the first allowed value"},
                    "output_folder": {"type": "string", "description": "Project folder for the sized part files"},
                    "file_name": {"type": "string", "description": "File name without extension (default: the standard designation)"},
                    "overwrite": {"type": "boolean", "default": False}
                },
                "required": ["part_path"]
            }
        ),
        Tool(
            name="get_thermal_results",
            description=(
                "Solved thermal study: min/max temperature (C), max heat flux (W/m2), heat flow (W) through named face sets "
                "and temperatures at probe points (mm)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "face_sets": {"type": "object", "additionalProperties": {"type": "array", "items": {
                            "type": "object",
                            "description": "Face spec: {point:[x,y,z] mm, body?} | {body, normal:'+X'..'-Z', at?: mm, tol?: mm} | {body, all:true}; optional within:{x:[a,b],y:[a,b],z:[a,b]} (mm, face box centre). body '*' = every body."
                        }}},
                    "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                    "zones": {"type": "object", "description": "Same {zones, default, probe_mm, exclude_bodies} as apply_thermal_zones: heat flow and min/max surface temperature per zone. Extra keys: temp_samples_per_face (default 2), flow_chunk (faces per heat-flow call, default 25), cold_below_c (number or {zone: number}: list faces with a sample below it, e.g. the dew point)"},
                    "study_name": {"type": "string"}
                },
                "required": []
            }
        ),
        Tool(
            name="show_thermal_plot",
            description="Show a temperature (C) or heat-flux (W/m2) plot of the solved thermal study and optionally capture it to an image.",
            inputSchema={
                "type": "object",
                "properties": {
                    "component": {"type": "string", "enum": ["temperature", "heat_flux", "gradient"], "default": "temperature"},
                    "filepath": {"type": "string", "description": "PNG/JPG path for a capture (optional)"},
                    "view_name": {"type": "string", "default": "*Isometric"},
                    "study_name": {"type": "string"}
                },
                "required": []
            }
        ),
        Tool(
            name="get_simulation_results",
            description="Extract von Mises stress (MPa), resultant displacement (mm), and engineering sanity checks.",
            inputSchema={
                "type": "object",
                "properties": {
                    "study_name": {"type": "string", "description": "Optional study name"}
                },
                "required": []
            }
        ),
        Tool(
            name="show_fea_results",
            description=(
                "Show a solved Simulation study as an MCP App: result plot image, max von Mises stress, max "
                "displacement, factor of safety against yield, a linear load what-if slider and a Re-solve button. "
                "Call after mesh_and_run_simulation. Clients without MCP Apps get the same numbers as text."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "study_name": {"type": "string", "description": "Optional study name (default: active study)"},
                    "yield_strength_mpa": {
                        "type": "number",
                        "description": "Material yield strength in MPa for the factor of safety. Omit to read it from the study material."
                    },
                    "view_name": {
                        "type": "string",
                        "default": "*Isometric",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "View orientation for the result plot image"
                    }
                },
                "required": []
            },
            meta={"ui": {"resourceUri": "ui://solidworks/fea.html"}}
        ),
        Tool(
            name="fea_action",
            description=(
                "Internal to the FEA results view: re-solve the study, change the view or set the yield strength, "
                "and return the updated results. Not for direct use; use mesh_and_run_simulation instead."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["rerun", "capture", "set_yield"],
                        "description": "rerun: mesh and solve again; capture: refresh the plot image; set_yield: change the yield strength"
                    },
                    "element_size_mm": {"type": "number", "description": "Element size for rerun (default: previous size or 2 mm)"},
                    "yield_mpa": {"type": "number", "description": "Yield strength in MPa for set_yield"},
                    "view": {
                        "type": "string",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "View orientation for the plot image"
                    }
                },
                "required": ["action"]
            },
            meta={"ui": {"resourceUri": "ui://solidworks/fea.html", "visibility": ["app"]}}
        ),

        # Knowledge & Operational Hardening Tools (Phase 5)
        Tool(
            name="search_knowledge",
            description="Search versioned local knowledge base for verified SOLIDWORKS API behaviors and code snippets.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keyword or phrase"},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Tag filters (e.g. ['simulation', 'win32com'])"
                    },
                    "interface": {"type": "string", "description": "API interface name (e.g. 'ICWStudy', 'IFace2')"},
                    "min_confidence": {"type": "number", "default": 0.0, "description": "Minimum confidence threshold (0.0 to 1.0)"}
                },
                "required": []
            }
        ),
        Tool(
            name="record_knowledge",
            description="Record a newly discovered or verified API behavior into the versioned local knowledge base.",
            inputSchema={
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Unique slug identifier (e.g. 'sw2025_feature_pattern')"},
                    "title": {"type": "string", "description": "Short descriptive title"},
                    "api_interface": {"type": "string", "description": "COM interface or class name"},
                    "api_member": {"type": "string", "description": "Member method or property name"},
                    "problem": {"type": "string", "description": "Failure description or unexpected quirk"},
                    "successful_approach": {"type": "string", "description": "Verified successful pattern or solution"},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Tags for categorization"
                    },
                    "promotion_state": {
                        "type": "string",
                        "default": "discovered",
                        "enum": ["discovered", "experimentally_verified", "documented", "confirmed", "version_specific"],
                        "description": "Evidence promotion tier"
                    },
                    "confidence": {"type": "number", "default": 0.8, "description": "Confidence level (0.0 to 1.0)"}
                },
                "required": ["id", "title", "problem", "successful_approach"]
            }
        ),

        # Diagnostics & Recovery Tools
        Tool(
            name="inspect_dialogs",
            description="Inspect active SolidWorks modal dialogs, error windows, prompts, and their text messages & buttons.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="dismiss_dialog",
            description="Dismiss a SolidWorks dialog window by clicking a specified button (e.g. 'OK', 'Cancel', 'Yes', 'No', 'Close', 'Rebuild') or sending a close signal. NOTE: If an operation timed out while blocked by this dialog, the abandoned call may still execute once unblocked and mutate the model (inspect state before retrying). New tool calls remain blocked until the modal dialog is dismissed.",
            inputSchema={
                "type": "object",
                "properties": {
                    "hwnd": {"type": "integer", "description": "Window handle (HWND) of the dialog. If omitted, targets the first active popup."},
                    "action": {"type": "string", "default": "OK", "description": "Button text or action (e.g. 'OK', 'Cancel', 'Yes', 'No', 'Close', 'Rebuild')"},
                    "force_close": {"type": "boolean", "default": False, "description": "Send WM_CLOSE directly to the window"}
                },
                "required": []
            }
        ),
        Tool(
            name="load_addin",
            description=("Dynamically load and activate a SolidWorks add-in at runtime: 'simulation', 'toolbox', "
                         "'routing', 'motion', part of any registered add-in's title ('visualize', 'flow simulation', "
                         "'plastics', 'cam', 'design checker', ...; get_capabilities lists them) or a DLL path. "
                         "PhotoView 360 was retired in SOLIDWORKS 2024; use 'visualize'."),
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Add-in nickname, part of a registered add-in title, or full path to DLL"}
                },
                "required": ["name"]
            }
        ),
        Tool(
            name="inspect_rebuild_errors",
            description="Inspect active document feature tree for rebuild errors, overdefined or dangling sketch relations, and broken assembly mates without opening UI dialogs.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="reset_sta_worker",
            description="Forcefully reset and restart the Single-Threaded Apartment (STA) COM worker thread to recover from permanently hung or abandoned calls. NOTE: (a) The abandoned call may still complete later if SolidWorks unblocks, and may mutate the model (inspect model/document state before retrying mutating tools). (b) If SolidWorks itself is blocked by an active modal dialog, calls dispatched to the newly created STA worker will also detect the modal dialog and block until dismissed.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),

        # MecAgent .NET 10 Runner & C# CAD SDK Tools
        Tool(
            name="inspect_topology",
            description=(
                "Inspect the model's B-Rep and feature hierarchy at a slash-delimited path (.NET runner). '' or '/' gives "
                "the root overview, 'FeatureName' its faces/edges/parameters, 'FeatureName/Face[0]' the face area, normal, "
                "UV bounds and adjacent edges with dihedral angles. With edges=true, returns every edge of the face at "
                "`path` (or of the selected face if path is empty) with type, start/end/mid coordinates in mm and length."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "default": "", "description": "Slash-delimited path to inspect"},
                    "show_equations": {"type": "boolean", "default": False, "description": "Include equation details for the root or a feature"},
                    "edges": {"type": "boolean", "default": False, "description": "Analyze the edges of the face at `path`"}
                },
                "required": []
            }
        ),
        Tool(
            name="find_related_files",
            description=(
                "Discover all related CAD files (parts, sub-assemblies, parent assemblies, and referencing `.SLDDRW` "
                "drawings) for the active document via `CadDataDiscoveryController.FindRelatedFiles`, including "
                "recursive `GetDocumentDependencies2` traversal, backward drawing discovery, OneDrive cloud-placeholder "
                "detection, and `SwDocumentMgr` Toolbox fastener filtering."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "max_drawings_probed": {
                        "type": "integer",
                        "default": 200,
                        "description": "Maximum candidate `.SLDDRW` files to probe during backward drawing search"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="modify_feature_by_path",
            description=(
                "Modify feature parameters directly by feature path via `SolidworksModificationController.ModifyFeatureParameterByPath` "
                "(e.g. extrusion depth_mm, reverse_direction, draft_enabled, draft_angle_deg, or fillet_radius_mm) with automatic rebuild."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "feature_path": {"type": "string", "description": "Slash-delimited feature path (e.g. 'Boss-Extrude1' or 'Fillet1')"},
                    "depth_mm": {"type": "number", "description": "New extrusion/cut depth in mm"},
                    "reverse_direction": {"type": "boolean", "description": "Reverse extrusion/cut direction"},
                    "draft_enabled": {"type": "boolean", "description": "Enable/disable draft on extrusion"},
                    "draft_angle_deg": {"type": "number", "description": "Draft angle in degrees"},
                    "fillet_radius_mm": {"type": "number", "description": "New constant fillet radius in mm"}
                },
                "required": ["feature_path"]
            }
        ),
        # lminventor Parity Tools: Sketch, Holes, Parameters, Compact Topology, Sheet Metal, Kinematics, Supervisor
        Tool(
            name="hole_linear",
            description=(
                "Place a hole on a planar face (face_axis == face_value) positioned parametrically at dist1 from "
                "ref1_axis==ref1_value and dist2 from ref2_axis==ref2_value. Verifies material removal via volume delta."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "face_axis": {"type": "string", "enum": ["x", "y", "z", "X", "Y", "Z"], "description": "Normal axis of target planar face"},
                    "face_value": {"type": "number", "description": "Coordinate value (mm) of the planar face along face_axis"},
                    "ref1_axis": {"type": "string", "enum": ["x", "y", "z", "X", "Y", "Z"], "description": "First reference edge constant axis"},
                    "ref1_value": {"type": "number", "description": "Coordinate (mm) of first reference edge"},
                    "dist1": {"type": "number", "description": "Distance (mm) from first reference edge"},
                    "ref2_axis": {"type": "string", "enum": ["x", "y", "z", "X", "Y", "Z"], "description": "Second reference edge constant axis"},
                    "ref2_value": {"type": "number", "description": "Coordinate (mm) of second reference edge"},
                    "dist2": {"type": "number", "description": "Distance (mm) from second reference edge"},
                    "diameter": {"type": "number", "default": 5.5, "description": "Hole diameter in mm"},
                    "depth": {"type": "number", "default": 0.0, "description": "Hole depth in mm (0 = through the whole part on both sides of the face; the result reports walls_pierced and verifies the hole radius)"},
                    "tapped": {"type": "boolean", "default": False, "description": "Whether hole is tapped"},
                    "cbore_diameter": {"type": "number", "default": 0.0, "description": "Counterbore diameter in mm (0 = none)"},
                    "cbore_depth": {"type": "number", "default": 0.0, "description": "Counterbore depth in mm"}
                },
                "required": ["face_axis", "face_value", "ref1_axis", "ref1_value", "dist1", "ref2_axis", "ref2_value", "dist2"]
            }
        ),
        Tool(
            name="manage_parameters",
            description=(
                "Global variables and equations. 'list': all global variables, equations and model dimensions. "
                "'add': a new global variable or equation (name='Width', expression='100mm'). "
                "'set': change an existing variable, equation or dimension expression and rebuild."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "add", "set"], "default": "list", "description": "Parameter action"},
                    "name": {"type": "string", "description": "add/set: parameter or dimension name (e.g. 'Width' or 'D1@Sketch1')"},
                    "expression": {"type": "string", "description": "add/set: value or formula (e.g. '100mm' or '\"Width\" * 2')"},
                    "units": {"type": "string", "default": "mm", "description": "Units (default: mm)"}
                },
                "required": []
            }
        ),
        Tool(
            name="list_topology",
            description=(
                "Compact one-line-per-entity table of a body's faces or edges with 1-based indices. "
                "Faces: '[i] Plane A=90000 c=(0.0,225.0,12.5) n=(0,0,1)'. Edges: '[i] L=200.0 mid=(0.0,-225.0,0.8)'. "
                "Use the indices for create_sketch face_index and flange edge_indices, and the coordinates for select by='centroid'."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["faces", "edges", "bodies"], "description": "What to list; 'bodies' lists every solid body of the part (index, name, bounding box, volume)"},
                    "body_index": {"type": "integer", "default": 1, "minimum": 1, "description": "1-based solid body index"},
                    "min_size": {"type": "number", "default": 0.0, "description": "Minimum face area in mm^2, or minimum edge length in mm"},
                    "max_count": {"type": "integer", "default": 60, "minimum": 1, "description": "Maximum entities to list"}
                },
                "required": ["kind"]
            }
        ),
        Tool(
            name="set_sheet_metal_thickness",
            description="Set the active sheet-metal thickness (mm), optional bend radius, and K-factor.",
            inputSchema={
                "type": "object",
                "properties": {
                    "thickness_mm": {"type": "number", "description": "Sheet thickness in mm"},
                    "bend_radius_mm": {"type": "number", "description": "Optional inner bend radius in mm"},
                    "k_factor": {"type": "number", "default": 0.5, "description": "Neutral axis K-factor"}
                },
                "required": ["thickness_mm"]
            }
        ),
        Tool(
            name="sheet_metal_face",
            description=(
                "Create a native sheet-metal Base-Flange from the active or last sketch. Closed profile: a flat plate. "
                "Open profile (one line chain, e.g. an L, U, Z or hat cross-section drawn with sketch_draw lines): extruded by"
                "`depth` with a real bend at every corner and a flat pattern; the result reports the bends and the "
                "flat-pattern size and checks volume against it. Segments must meet end to end and be longer than "
                "the bend radius."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "thickness_mm": {"type": "number", "description": "Optional override thickness in mm"},
                    "bend_radius_mm": {"type": "number", "description": "Optional override bend radius in mm"},
                    "reverse_dir": {"type": "boolean", "default": False, "description": "Closed profile: thickness grows along the sketch normal by default, true = opposite side (verified, thickness_side). Open profile: moves the thickness to the other side of the drawn lines. Which side the default takes depends on the direction the chain was drawn in, so read sketch_extent.world_min_mm/world_max_mm in the result (drawn lines +/- thickness) and re-create with the opposite reverse_dir if the material is on the wrong side"},
                    "depth": {"type": "number", "description": "Open profile only (required there): extrude length in mm"},
                    "both_directions": {"type": "boolean", "default": False, "description": "Open profile: mid-plane extrude, depth is the total"},
                    "reverse_extrude": {"type": "boolean", "default": False, "description": "Open profile: extrude to the other side of the sketch plane"}
                },
                "required": []
            }
        ),
        Tool(
            name="flange",
            description=(
                "Sheet-metal Edge-Flange (real bend, unfolds in the flat pattern) on straight edges given by 1-based "
                "edge_indices from list_topology kind='edges'. The wall rises along the normal of the face the edge "
                "belongs to: an edge of the top face bends up, of the bottom face down. distance = height to the "
                "wall's end. position: material_inside (outer face flush with the old edge, size unchanged), "
                "material_outside or bend_outside. Check the reported box and flat size. A flange trims the sheet, so "
                "list edges again before the next one. plain_wall=true: a square 90-degree wall without a bend."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "edge_indices": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                        "description": "1-based edge indices on body"
                    },
                    "distance": {"type": "number", "default": 25.0, "description": "Flange height in mm"},
                    "angle": {"type": "number", "default": 90.0, "description": "Bend angle in degrees (plain_wall: 90 only)"},
                    "position": {"type": "string", "enum": ["material_inside", "material_outside", "bend_outside"],
                                 "default": "material_inside", "description": "Where the flange sits relative to the original edge"},
                    "end_offsets": {"type": "array", "items": {"type": "number", "minimum": 0}, "minItems": 2, "maxItems": 2,
                                    "description": "Edge flange only: [low, high] mm to stop the wall short of the edge's two ends (low = the end with the smaller world coordinate along the edge). Needed where flanges on neighbouring edges meet at a corner: a wall that runs into them is rejected with an error"},
                    "plain_wall": {"type": "boolean", "default": False, "description": "true = simple extruded wall without a bend instead of a sheet-metal edge flange"},
                    "body_index": {"type": "integer", "default": 1, "minimum": 1, "description": "1-based body index"}
                },
                "required": ["edge_indices"]
            }
        ),
        Tool(
            name="sheet_metal_cut",
            description="Cut perpendicular through the sheet-metal part using the active or last sketch profile.",
            inputSchema={
                "type": "object",
                "properties": {
                    "through_all": {"type": "boolean", "default": True, "description": "Cut through entire sheet"},
                    "depth": {"type": "number", "description": "Optional finite cut depth in mm"},
                    "normal_cut": {"type": "boolean", "default": True, "description": "Ensure normal cut perpendicular to sheet face"}
                },
                "required": []
            }
        ),
        Tool(
            name="delete_assembly_constraint",
            description="Delete a specific assembly mate / constraint by name.",
            inputSchema={
                "type": "object",
                "properties": {
                    "constraint_name": {"type": "string", "description": "Name of the mate to delete (e.g. 'Coincident1')"}
                },
                "required": ["constraint_name"]
            }
        ),
        Tool(
            name="explode_assembly",
            description=(
                "Exploded views of the active assembly configuration. 'add_steps' adds translation steps "
                "(each {components: [names or paths as list_components shows them], direction: '+X'|'-X'|'+Y'|'-Y'|'+Z'|'-Z' "
                "in assembly axes, distance: mm}), creating the configuration's exploded view if needed, and shows it exploded; "
                "each step reports the measured translation. 'show' / 'collapse' toggle the exploded state, 'list' returns views "
                "and steps, 'delete_steps' removes named steps (all when step_names is omitted). Activate or create the target "
                "configuration (e.g. 'Exploded') with manage_configuration first."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add_steps", "show", "collapse", "list", "delete_steps"], "default": "add_steps"},
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "components": {"type": "array", "items": {"type": "string"}},
                                "direction": {"type": "string", "enum": ["+X", "-X", "+Y", "-Y", "+Z", "-Z"]},
                                "distance": {"type": "number", "description": "Distance in mm (> 0)"}
                            },
                            "required": ["components", "direction", "distance"]
                        },
                        "description": "Explode steps for add_steps, applied in order"
                    },
                    "view_name": {"type": "string", "description": "Exploded view to show/collapse (default: the configuration's first)"},
                    "step_names": {"type": "array", "items": {"type": "string"}, "description": "Steps to delete (delete_steps)"}
                },
                "required": ["action"]
            }
        ),
        Tool(
            name="manage_subassembly_kinematics",
            description=(
                "Manage component/subassembly kinematic states: 'set_grounded' (fix), 'set_floating' (unfix), "
                "'set_flexible', 'set_rigid', or 'enforce_rigidity' (fix all static components except exclude_keywords)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["set_grounded", "set_floating", "set_flexible", "set_rigid", "enforce_rigidity", "fix", "unfix"],
                        "default": "set_flexible",
                        "description": "Kinematic action to apply"
                    },
                    "occurrence_name": {"type": "string", "description": "Target component/subassembly occurrence name"},
                    "exclude_keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Keywords of moving components to leave floating during enforce_rigidity"
                    }
                },
                "required": ["action"]
            }
        ),
        Tool(
            name="inspect_assembly_kinematics",
            description="Audit assembly hierarchy for fixed vs floating components, rigid vs flexible subassemblies, and mate health.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="drive_kinematic_motion",
            description="Interpolate a driving mate dimension from start_value to end_value across steps with live rebuilds and optional collision check.",
            inputSchema={
                "type": "object",
                "properties": {
                    "constraint_name": {"type": "string", "description": "Driving mate or dimension name (e.g. 'Distance1' or 'D1@Angle1')"},
                    "start_value": {"type": "number", "default": 0.0, "description": "Starting dimension value"},
                    "end_value": {"type": "number", "default": 90.0, "description": "Ending dimension value"},
                    "steps": {"type": "integer", "default": 10, "minimum": 1, "description": "Number of interpolation steps"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "deg", "inch", "m", "cm"], "description": "Dimension unit"},
                    "check_interference": {"type": "boolean", "default": False, "description": "Run collision check at each step"}
                },
                "required": ["constraint_name", "start_value", "end_value"]
            }
        ),
        Tool(
            name="show_motion_scrubber",
            description=(
                "Open the motion scrubber (MCP App) for one driving mate dimension of the active assembly: the user "
                "drags it through min_value..max_value with a live viewport and an interference check at each "
                "position, and can sweep the range for a collision map. Get the mate name from "
                "inspect_assembly_kinematics and the range from the design (joint limits). In clients without MCP "
                "Apps use drive_kinematic_motion."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "constraint_name": {"type": "string", "description": "Driving mate or dimension name (e.g. 'Angle1' or 'D1@Distance1')"},
                    "min_value": {"type": "number", "description": "Low end of the range"},
                    "max_value": {"type": "number", "description": "High end of the range"},
                    "unit": {"type": "string", "default": "mm", "enum": ["mm", "deg", "inch", "m", "cm"], "description": "Unit of the range"},
                    "step": {"type": "number", "description": "Slider step (default: 1 deg, or 1/100 of the range)"},
                    "check_collisions": {"type": "boolean", "default": True, "description": "Run interference detection after every move"},
                    "view_name": {
                        "type": "string",
                        "default": "*Isometric",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "Initial view orientation"
                    }
                },
                "required": ["constraint_name", "min_value", "max_value"]
            },
            meta={"ui": {"resourceUri": "ui://solidworks/motion.html"}}
        ),
        Tool(
            name="motion_action",
            description=(
                "Internal to the motion scrubber view: move the mechanism, sweep the range, change the view or the "
                "collision check, and return the new state. Not for direct use; use drive_kinematic_motion instead."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["move", "sweep", "capture", "restore", "set_check"],
                        "description": "move: go to value; sweep: check `steps` positions across the range; capture: refresh the image; restore: back to the starting position; set_check: turn the per-move collision check on or off"
                    },
                    "value": {"type": "number", "description": "Target position for move"},
                    "steps": {"type": "integer", "minimum": 2, "maximum": 60, "description": "Number of intervals for sweep"},
                    "check_collisions": {"type": "boolean", "description": "For set_check"},
                    "view": {
                        "type": "string",
                        "enum": ["*Isometric", "*Front", "*Top", "*Right", "*Back", "*Left", "*Bottom"],
                        "description": "View orientation for the image"
                    }
                },
                "required": ["action"]
            },
            meta={"ui": {"resourceUri": "ui://solidworks/motion.html", "visibility": ["app"]}}
        ),
        Tool(
            name="manage_positional_representations",
            description="Manage named mechanism states (Positional Representations) via Assembly Configurations and mate overrides ('list', 'create', 'activate', 'set_override').",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "create", "activate", "set_override"],
                        "default": "list",
                        "description": "Positional representation action"
                    },
                    "name": {"type": "string", "description": "Representation / configuration name (e.g. 'Porta_Aberta_Max')"},
                    "constraint_name": {"type": "string", "description": "Target mate/constraint name for 'set_override'"},
                    "value": {"type": "string", "description": "Override dimension value (e.g. '90 deg' or '380 mm')"},
                    "suppress_constraint": {"type": "boolean", "description": "Optional mate suppression state in this representation"}
                },
                "required": ["action"]
            }
        ),
        Tool(
            name="apply_material_appearance",
            description=(
                "Apply a named appearance ('Gold', 'Smooth - White', 'Clear Glass', 'Aluminum - Polished', etc.) or custom "
                "RGB/reflectivity/transparency. An unknown name needs color_rgb (it then becomes a custom label). The colour is "
                "read back and features with their own colour that hide a part-level colour are listed. This is visual only: "
                "use set_material for the engineering material (density, mass)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "appearance_name": {"type": "string", "default": "Smooth - White", "description": "Preset appearance name"},
                    "color_rgb": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 0, "maximum": 255},
                        "minItems": 3,
                        "maxItems": 3,
                        "description": "Optional custom [R, G, B] override"
                    },
                    "reflectivity": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Optional specular reflectivity (0.0–1.0)"},
                    "transparency": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Optional transparency (0.0–1.0)"},
                    "target_type": {"type": "string", "enum": ["part", "feature", "occurrence", "component"], "default": "part", "description": "Scope to apply appearance"},
                    "target_name": {"type": "string", "description": "Feature or component name when target_type != 'part'"}
                },
                "required": []
            }
        ),
        Tool(
            name="set_material",
            description=(
                "Assign an engineering material from a SolidWorks material database to the active part (sets density "
                "and mechanical properties used for mass and simulation), e.g. 'AISI 304', '6061-T6 (SS)', 'ABS'. "
                "The assignment is read back; mass is reported."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "material_name": {"type": "string", "description": "Material name exactly as in the database"},
                    "database": {"type": "string", "default": "SOLIDWORKS Materials", "description": "Material database name"},
                    "configuration": {"type": "string", "default": "", "description": "Configuration name ('' = active)"}
                },
                "required": ["material_name"]
            }
        ),
        Tool(
            name="supervisor_clean_processes",
            description="Audit all running SolidWorks processes, identify orphaned headless zombies (not in ROT or no window), and optionally terminate them when confirm=True.",
            inputSchema={
                "type": "object",
                "properties": {
                    "confirm": {"type": "boolean", "default": False, "description": "Set True to terminate orphaned zombie processes; False for dry-run audit"},
                    "target_pids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Optional explicit list of PIDs to terminate when confirm=True"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="transaction",
            description=(
                "Protect multi-step edits. 'begin' / 'commit' / 'abort' bracket a batch with volume-delta tracking: abort "
                "deletes features added since begin and undoes other geometry changes, and reports failure if the "
                "geometry could not be restored (renames and other non-geometric edits are not rolled back). "
                "'checkpoint' records a named point in the feature tree and saves a backup copy of the document; "
                "'rollback' deletes every feature added after that checkpoint."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["begin", "commit", "abort", "checkpoint", "rollback"],
                        "default": "begin",
                        "description": "Transaction action"
                    },
                    "name": {"type": "string", "description": "Transaction label, or the checkpoint name (required for checkpoint/rollback)"},
                    "description": {"type": "string", "description": "checkpoint: optional note"}
                },
                "required": []
            }
        ),
        Tool(
            name="reload_api",
            description="Hot-reload solidworks_mcp Python modules in-place without dropping the active SolidWorks COM session.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
    ]

    for t in tools:
        schema = t.input_schema
        schema["additionalProperties"] = False
        for p_name, p_spec in schema.get("properties", {}).items():
            if p_name in ("radius", "depth", "distance", "thickness") and p_spec.get("type") == "number":
                if t.name in ("hole_linear", "add_mate", "sheet_metal_cut") and p_name in ("depth", "distance"):
                    p_spec["minimum"] = 0
                else:
                    p_spec["exclusiveMinimum"] = 0
            is_length_unit = (
                (p_name == "unit" and t.name not in _NON_LENGTH_UNIT_TOOLS)
                or p_name == "coord_unit"
            )
            if is_length_unit:
                # No schema default: the server substitutes the session unit (see set_units).
                p_spec.pop("default", None)
                p_spec["description"] = _LENGTH_UNIT_HINT
    return tools


@lru_cache(maxsize=1)
def tool_definitions() -> List[Tool]:
    """The tool catalog (built once)."""
    return _build_tools()


@lru_cache(maxsize=1)
def _validators() -> Dict[str, Draft202012Validator]:
    return {t.name: Draft202012Validator(t.input_schema) for t in tool_definitions()}


def length_unit_arguments(name: str) -> List[str]:
    """Names of the arguments of a tool that carry a length unit."""
    tool = next((t for t in tool_definitions() if t.name == name), None)
    if tool is None:
        return []
    props = tool.input_schema.get("properties", {})
    return [
        p for p in ("unit", "coord_unit")
        if p in props and not (p == "unit" and name in _NON_LENGTH_UNIT_TOOLS)
    ]


def validate_tool_arguments(name: str, arguments: Dict[str, Any]) -> Optional[str]:
    """Validate arguments against the tool's input schema. Returns an error string or None."""
    validator = _validators().get(name)
    if validator is None:
        return f"Unknown tool: {name}"
    errors = sorted(validator.iter_errors(arguments), key=lambda e: list(e.absolute_path))
    if not errors:
        return None
    return "; ".join(
        f"{'.'.join(str(p) for p in e.absolute_path) or 'arguments'}: {e.message}" for e in errors
    )
