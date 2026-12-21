---
name: solidworks-modeling
description: >-
  Parametric 3D part modeling in SolidWorks through the `solidworks` MCP server: sketches (sketch-local or
  world coordinates), extrudes, cuts, revolves, shells, patterns, mirrors, Hole Wizard, fillets/chamfers, sheet
  metal, swept tubes, multi-body parts, global variables, configurations, custom properties, face/edge selection
  and geometry verification. Use for any request to create, edit or inspect a single part (.sldprt), even when
  the user does not say "SolidWorks", e.g. "model a bracket", "cut a hole", "add a fillet", "sheet metal
  flange", "make this wall 3 mm", or in Portuguese "modelar peça", "extrusão", "corte extrudido", "chapa metálica".
---

# SolidWorks part modeling

> **First SolidWorks request of the session:** call `plugin_updates {"action": "status"}` once. If its state is `ask_user`, ask the user in one short question whether to turn on automatic updates for the SolidCADWorks plugin, then call it with `"enable"` or `"decline"` and carry on. For any other state, say nothing about updates.

The tool schemas already list every argument. This file covers what the schemas cannot: how the tools
behave, in what order to use them, and how to check the result. For a complete worked example, read
[reference/recipes.md](reference/recipes.md).

**Standard and bought parts** (bolts, nuts, washers, bearings, motors…) are not modeled by default. Model
the holes and seats they need and get the parts as `solidworks-purchased-parts` says (Toolbox if installed,
else ask: download or model). To model one, look up the standard's dimension table on the web and cite the
source (details in `solidworks-purchased-parts`).

Related skills: assemblies → `solidworks-assemblies`; drawings → `solidworks-drawings`; FEA → `solidworks-simulation`; manufacturability
limits → `solidworks-dfm`; dialogs, rebuild errors, a stuck session → `solidworks-diagnostics`.

Use the dedicated tools for everything they cover. `execute_code` is consent-gated (the user must agree in
chat) and is only for operations no tool provides.

## Workflow

1. `get_feature_tree {"detail": "context", "depth": 2}` on an unfamiliar model: open documents, selection
   and feature overview in one call.
2. Build in this order, one feature per sketch:
   1. base body;
   2. main cuts and cavities;
   3. bosses and pads sketched on existing faces;
   4. ribs;
   5. reference planes, then features built on them;
   6. holes, chamfers and fillets last.

   A single sketch for a whole complex part gives self-intersecting loops and rebuilds that break on the
   first edit. Fillets applied early split the faces and edges that later sketches and selections rely on.
3. After every feature, check the result (next section). Fix a wrong feature before building on it.
4. Finish with `inspect_model`, `verify_model` against the intended size, and a `capture_viewport` you
   actually look at.

## Check every feature

Every feature tool appends `| V <volume> (<delta> mm³) | F<faces> E<edges>` to its result. Work out the
expected volume change before the call and compare. A cut that removed nothing, or a boss that went the
wrong way, shows up here first.

- `inspect_model {}`: body count, exact bounding box, volume, area, centre of mass, rebuild errors. Expect
  one body unless multi-body is intended. Stray bodies break mates, mass properties and meshing.
- `verify_model {"expected_dx": 120, "expected_dy": 80, "expected_dz": 35, "expected_bodies": 1, "tolerance_mm": 0.2}`
  checks the final size.
- `list_topology {"kind": "bodies"}` lists each body with its box and volume.
- `measure_entities {"entities": [{"face": [0, 25, 10]}, {"face": [100, 25, 10]}]}` measures distances and
  angles between two faces, edges, vertices, planes (`{"plane": "Top"}`) or features (`{"feature": "Axis1"}`),
  or the length / area / diameter of one entity.

## Sketches

- `create_sketch {"plane": "Front"}` for a standard plane. `create_sketch {"face_point": [0, 0, 15]}`
  sketches on the planar face that contains the point. Anchor secondary features to faces of the existing
  body; don't build floating sketches at guessed coordinates.
- **Drawing:** one tool, `sketch_draw`, with `shape` = `line`, `circle`, `rectangle`, `arc`, `polygon`,
  `profile` or `text`; only that shape's arguments are accepted, and a missing one is named in the error.
  `sketch_draw {"shape": "circle", "x": 0, "y": 0, "radius": 10}`,
  `sketch_draw {"shape": "rectangle", "x1": -50, "y1": -25, "x2": 50, "y2": 25}`.
- **Sketch-local vs world coordinates.** `x`/`y` arguments are sketch-local, and sketch axes often differ
  from world axes. On the Top plane, sketch y is world −Z; on a face whose normal is −Z, sketch x is world −X.
  When the part lives in a global coordinate system, pass world points instead:
  `corner1`/`corner2` (rectangle), `center` (circle, arc, polygon), `start`/`end` (line),
  `start`/`mid`/`end` (3-point arc), `world_points` (profile). A world point must lie on the sketch
  plane within 0.01 mm, otherwise the call fails and names the plane position. Each draw result reports where
  the entity landed in world coordinates.
- Polygon: `radius` is the circumradius (centre to corner) by default. With `"flats": true` it is the
  inscribed radius, so a hexagon with across-flats `s` is `radius = s/2`.
- `profile` (`"points": [[x, y], ...]`) handles straight-edged outlines only. Arcs need `"shape": "arc"`.
- More shapes: `slot` (`width` + `start`/`end`; add `center` for an arc slot), `ellipse` (`radius`,
  `minor_radius`, `rotation`), `spline` (`world_points`, `closed`), `point` (`center`).
- **Editing a sketch:** `sketch_edit` with `action` = `fillet` / `chamfer` (corner `{"point": ...}`s),
  `offset` (a `{"segment": ...}`, `distance`, `reverse` for the other side), `convert` (`model_entities`:
  model edges/faces projected into the sketch), `trim` (pick ON the piece to remove), `extend`, `mirror`
  (`mirror_line`), `linear_pattern`, `circular_pattern` (`center`, `count`). Each result lists the created
  entities in world mm.
- **More part features** (sketch names from `get_feature_tree`; faces/edges as `{"face": [x, y, z]}`):
  `loft` (`profiles` in order, `guides`, `cut`), `sweep` (`profile` + `path`, `cut`), `rib` (open contour
  sketch, `thickness`), `draft` (`neutral` plane/face, `faces`, `angle`), `cosmetic_thread` (`edge`,
  `diameter`, `depth`/`through`), `reference_geometry` (`axis` / `point` / `coordinate_system`),
  `body_edit` (`split` with a plane `tool`, `delete`, `keep`), `curve` (`helix`/`spiral` around a sketch
  circle, `split_line`, `projected`, `composite`, `xyz`), `wrap` (sketch onto a face: emboss/deboss/scribe),
  `face_edit` (`delete` / `offset` / `translate` faces, also on imported STEP bodies). Each reports the
  feature name and the volume and body-count change.
- **Surfaces:** `surface` with `kind` = extrude / revolve / loft / sweep / planar / offset / fill / ruled /
  knit (`form_solid` closes a watertight set into a solid) / trim (`sketch` = trim line facing the surface,
  `remove` = a point on each piece to delete) / extend / thicken / cut (a surface cuts the solid).
- **Sheet metal extras:** `sheet_metal_edit` `hem` (edges), `sketched_bend` / `jog` (a line sketched ON the
  face + the fixed `face`), `convert` (solid to sheet metal), `closed_corner`, `flatten` / `fold`.
- **Weldments:** `weldment` `profiles` (library: standard -> types -> sizes), `structural_member` (sketch
  lines + standard/type/size, corner miter/butt), `trim`, `end_cap`, `gusset`, `cut_list` (lengths, angles).
- **Mold tools:** `mold` `parting_line` (pull plane + parting edges) -> `shutoff` -> `parting_surface` ->
  `tooling_split` (block outline sketch on the parting plane; cavity block up, core block down, part kept).
  Shrinkage first with `scale_body`. `close_sketch` returns the sketch name these tools take.
- **3D sketch:** `create_sketch {"plane": "3d"}`, then `sketch_draw` `line` (`start`/`end`), `spline`
  (`world_points`) and `point` (`center`) in world coordinates, e.g. a sweep path.
- Use true circles and arcs, never chains of short lines. Faceted profiles can't be found by
  `surface_type: "cylinder"` selection, break fillets and Hole Wizard placement, and machine badly.
- **Sketches are fully defined automatically.** When `close_sketch`, `extrude_sketch`, `cut_extrude`,
  `revolve_sketch`, `sheet_metal_face` or `sheet_metal_cut` ends a sketch, the server runs Fully Define on it
  and ties the profile to the origin. The geometry does not move. The result ends with
  `| sketch fully defined (+N dimensions)` and carries `sketch_constraints`; if it says the sketch was left
  under-defined, the feature was still built, so fix the sketch only if the user needs it parametric.
  - Then `get_dimensions` lists the sketch dimensions (`D1@Sketch1`, ...), and `set_dimension` and the
    interactive studio can drive them.
  - **Design intent:** the automatic scheme is generic (often baseline dimensions from a corner). When sizes
    matter to the user (overall width, hole spacing, distance from an edge), add those first, before ending
    the sketch; Fully Define keeps them and only fills the gaps:
    `sketch_constrain {"action": "dimension", "kind": "horizontal", "entities": [{"segment": [50, 0]}], "value": 100}`,
    `sketch_constrain {"action": "relation", "relation": "coincident", "entities": [{"point": [0, 0]}, {"origin": true}]}`.
    Entities are picked by sketch x/y: `point` = an end point or centre, `segment` = the line/arc/circle
    through that spot. `sketch_constrain {"action": "fully_define"}` runs the same step on demand.
  - `create_sketch {"constrain": false}` leaves one sketch as drawn (under-defined), for example a
    throw-away construction sketch. The user can turn the automatic step off with the environment variable
    `SW_MCP_AUTO_CONSTRAIN=0`.
- `create_reference_plane` makes offset, angled, mid- and three-point planes from faces, edges, vertices or
  planes; sketch on one with `create_sketch {"plane_name": "Plane1"}`.

## Features

- `extrude_sketch` / `cut_extrude`: `both_directions: true` makes `depth` the **total** thickness (half
  each side).
- `extrude_sketch` only:
  - `merge: false` keeps the extrusion as a separate body.
  - `draft_angle` tapers the walls.
  - `reverse_dir: true` extrudes to the other side of the sketch plane.
- For a cut sketched inside material, pass `reverse_dir` explicitly and read the reported range.
  Without it, the tool tries both directions and keeps the one that removes material.
- `revolve_sketch` reports the volume change and the X/Y/Z range of the new faces. For a partial revolve,
  check which side it turned to (`reverse_dir`, or `both_directions` for a symmetric one).
- `create_shell {"thickness": 2, "face_indices": [3]}` takes 1-based face indices from
  `list_topology {"kind": "faces"}`. Indices change after every feature, so list them right before.
- `create_pattern`:
  - **Linear:** always pass `direction1` (`"+x"`, `"-z"`, …). Without it the direction is an arbitrary edge.
    The tool flips the direction if the instances went the wrong way.
  - **Circular:** `num1`, `angle`, `equal_spacing`.
  - **Mirror:** with `feature_name` it mirrors those features; without it, all bodies are mirrored and merged
    (`merge: false` keeps the copy separate). Model half of a symmetric part, then mirror.
- **Holes:** for a standard fastener size, use `create_hole_wizard {"size": "M6", "point": [x, y, z]}` with the
  hole centre on a planar face (or select that point first with `select {"by": "point", "target_type": "face"}`).
  Check `hole_center_mm` in the result. A plain drilled hole (`hole_type` "hole", size "M6" or a drill
  diameter like "6.6") comes out as a cut feature, because the SolidWorks API refuses plain Hole Wizard holes. The fastener comes from `standard` + `hole_type`; `fastener_type` is
  ignored. The feature is named like "CBORE for M6 Hex Socket Head Cap Screw1": take the name from the
  result before patterning it.
  A circular pattern uses a pre-selected axis, otherwise the largest cylindrical face.
  `hole_linear` places a plain or tapped hole by distances from two reference faces. Its arguments are
  always millimetres, and `depth: 0` means through all. It returns `feature_names` (hole, then counterbore).
- `fillet_edges` / `chamfer_edges` act on the current selection. A `select` that matches nothing clears the
  selection, so the fillet then fails instead of acting on stale edges. Check `total_selection_count` in the
  select result before a multi-edge fillet.
- `scale_body {"scale": 1.015}` scales the solid bodies (about the origin, or `"about": "centroid"`; or
  `scale_x`/`scale_y`/`scale_z`), e.g. mold shrinkage compensation (1 + shrinkage).
- `sweep_tube {"points": [[0, 0, 0], [0, 0, 100], [80, 0, 100]], "diameter": 8, "bend_radius": 15}` sweeps a
  round solid along a 3D polyline (pipes, wire rods, harnesses). `merge: false` keeps it as a separate body.
- `combine_bodies {"operation": "subtract", "main_body": 1, "tool_bodies": [2, 3]}` (also `add`,
  `intersect`). Body indices come from `list_topology {"kind": "bodies"}`.
- `move_bodies {"translate": [0, 225, -520]}` moves bodies (default all; `bodies`, `copy`) by a vector,
  e.g. an imported or locally built body to its global position. Check the reported boxes.

## Selection

All selection goes through `select`, with the method chosen by `by`:

| `by` | Use when | Example |
| :--- | :--- | :--- |
| `geometry` | You can describe the entity (type, normal, axis, radius, length). The default. | `select {"by": "geometry", "surface_type": "cylinder", "radius": 5}` |
| `centroid` | You have coordinates from `list_topology` (always mm). `"locate_only": true` returns the index without selecting. | `select {"by": "centroid", "target_type": "edge", "x": 25, "y": 0, "z": 20}` |
| `name` | Named planes, features and bodies. | `select {"by": "name", "target_type": "plane", "name": "Front Plane"}` |
| `point` | The entity under a known 3D point. | `select {"by": "point", "point": [0, 0, 20]}` |
| `path` | You have a topology path from `inspect_topology`. | `select {"by": "path", "path": "Boss-Extrude1/Face[0]/Edge[2]"}` |

- `"append": true` adds to the current selection. `"mark"` sets the selection mark.
- With `by: geometry`:
  - `normal` matches planar faces only.
  - `axis` matches cylinders and cones in either sense. Each matched cylinder reports `radius_mm`,
    `axis_point_mm` (the hole centre) and `span_along_axis_mm`. This is how to read hole patterns off a
    bought STEP part.

## Units

Lengths use the session unit (`mm` unless `set_units` changed it) or a per-call `"unit"`. These are always
millimetres regardless: `hole_linear`, `verify_model`, `select` by centroid, and every argument ending in `_mm`.

## Sheet metal

1. `set_sheet_metal_thickness {"thickness_mm": 1.5, "bend_radius_mm": 1.5, "k_factor": 0.5}`.
2. Sketch the blank, then `sheet_metal_face {}`.
   - A closed profile makes a plate.
   - An open line chain plus `depth` makes a formed section with real bends.
   - Read `sketch_extent` to see which side the thickness went.
3. `list_topology {"kind": "edges"}`, then `flange {"edge_indices": [3], "distance": 25}`.
   - Re-list the edges before every flange: each flange trims the sheet.
   - Where flanges on neighbouring edges meet at a corner, pass `end_offsets: [low, high]` (mm).
   - `plain_wall: true` builds a wall without a bend.
4. Sketch cut-outs on a face, then `sheet_metal_cut {"through_all": true}`.
5. Save the part, then `export_flat_pattern_dxf {"filepath": "C:/.../Bracket_flat.dxf"}` for laser or plasma
   cutting (bend lines included); the result gives the flat size.

Not supported: hem, miter flange, form tools. Don't model a sheet-metal enclosure by pocketing a solid
block; use these tools or `create_shell`. Check bend radii and hole-to-bend distances with `solidworks-dfm`.

## Parameters, configurations, properties

- `manage_parameters {"action": "add", "name": "Width", "expression": "100mm"}` adds a global variable that
  several features should follow. Use `set_dimension` for a one-off change. `get_dimensions` lists the
  dimension names.
- `manage_configuration` lists, adds, activates, renames and deletes configurations.
- `explode_assembly` builds exploded views in the active configuration: `add_steps` with `{components, direction: "+X".."-Z" (assembly axes), distance mm}` per step, then `show` / `collapse` / `list` / `delete_steps`. Check each step's reported `translation_mm`.
- Thermal studies: `create_simulation_study` (study_type thermal, steady state) on a multi-body thermal-model part, then `set_study_body_materials` (per body, override `KX`/`DENS`/`C`; it fails if a body has no conductivity), `add_thermal_load` (convection h + bulk °C, fixed temperature, heat flux, heat power) on face sets (`{body, normal, at, within}` or `{point}`; check the reported area), `mesh_and_run_simulation`, `get_thermal_results` (min/max °C, heat flow through face sets: `net_into_solid_w`, probes) and `show_thermal_plot`.
- `manage_custom_properties`: an empty `configuration` means file-level properties.
- `manage_feature`: suppress, rename, delete (`delete_absorbed` also removes the feature's sketches),
  reorder, `set_color`.

## Reading an existing model

- `get_feature_tree {"detail": "parametric"}`: typed feature parameters, equations, sketch loops and
  dimensions.
- `inspect_topology {"path": "Boss-Extrude1/Face[0]", "edges": true}`: edges of a face with coordinates.
- `modify_feature_by_path {"feature_path": "Boss-Extrude1", "depth_mm": 25}`: edit depth, draft or fillet
  radius directly.
- `find_related_files {}`: parent assemblies and drawings.

`detail: context`, `detail: parametric`, `inspect_topology`, `modify_feature_by_path`, `find_related_files`,
`select` by path and `capture_viewport {"mode": "overview"}` run in the bundled .NET runner. If one reports the
runner is unavailable, use the other modes.

## Appearance and images

- `apply_material_appearance` sets a named appearance or a custom `color_rgb`. A material assigned with
  `set_material` brings its own appearance; a part-level custom colour replaces it (the material stays).
- `capture_viewport`:
  - `{"view_name": "*Isometric"}` for one view.
  - `{"mode": "overview"}` for a seven-view sheet, the best final check.
  - `{"mode": "showcase", ...}` for an explicit camera and display style.

## Risky multi-step edits

Wrap them in `transaction {"action": "begin"}` … `{"action": "commit"}`. On failure call
`{"action": "abort"}` and read the result: `success: false` means the model was not fully restored and must
be inspected. See `solidworks-diagnostics`.

## Life cycle assessment (Sustainability)

`sustainability` runs SOLIDWORKS Sustainability on the active part. Assess one part at a time: open, assess, save,
close, then open the next. SolidWorks crashed when a second document was opened after an assessment.

1. `{"action": "list_options", "material_class": "Plastics"}`: material names, their processes and default energy use.
2. `{"action": "set_inputs", "inputs": {...}}`: only the values to change. Read `refused` (not accepted, e.g.
   recycled content on most materials) and `changed_as_side_effect` in the result.
3. `{"action": "results"}`: recalculated impacts per life cycle stage. `{"action": "save_report"}`: docx needs Word closed.

Compare variants with the same regions, transport, end of life and durations. Say which materials are stand-ins
(PLA and PETG are not in the database) and that its data is from 2014.
