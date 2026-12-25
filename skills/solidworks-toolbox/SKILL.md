---
name: solidworks-toolbox
description: >-
  SolidWorks Toolbox through the `solidworks` MCP server: loading the Toolbox add-in, choosing library
  hardware (ISO, DIN, ANSI bolts, nuts, washers, bearings), picking the size configuration, inserting it into
  assemblies and mating it to holes. The first choice for standard hardware whenever the Toolbox is
  installed (solidworks-purchased-parts checks), and whenever the user asks for Toolbox parts, e.g. "insert
  a Toolbox bolt", "add standard washers from the Toolbox library", or "inserir parafuso da Toolbox".
---

# SolidWorks Toolbox hardware

> **First SolidWorks request of the session:** call `plugin_updates {"action": "status"}` once. If its state is `ask_user`, ask the user in one short question whether to turn on automatic updates for the SolidCADWorks plugin, then call it with `"enable"` or `"decline"` and carry on. For any other state, say nothing about updates.

Toolbox parts are library files with one configuration per size: choose the size, insert the part, then
mate it like any other component.

This is the first source for standard hardware when the Toolbox is installed. If it isn't, or the part isn't in
the library, `solidworks-purchased-parts` asks the user whether to download it or model it from the standard.
For mates and checks in general, see `solidworks-assemblies`.

## Workflow

1. `load_addin {"name": "toolbox"}` (code 2 = already loaded). If it reports that Toolbox is not registered,
   go back to `solidworks-purchased-parts` (ask: download or model). The Toolbox data folder is found from the part path and the SolidWorks registry setting (`C:\SOLIDWORKS Data` by default); another
   location is set with the `SW_MCP_TOOLBOX_DIR` environment variable. Both are readable by the server.
2. **Make the part at the size you need with `toolbox_part`.** Toolbox library files hold only
   `Default`/`PreviewCfg`: the sizes are in the Toolbox database, and `manage_configuration` cannot pick them.
   1. `toolbox_part {"action": "sizes", "part_path": "..."}` lists the sizes. Add `"size"` to see the options
      for that size (e.g. Length).
   2. `toolbox_part {"action": "create", "part_path": "...", "size": "M4", "options": {"Length": 10},
      "output_folder": "<project>/Toolbox"}` saves a standalone part at that size (the library file is never
      changed). Check `box_mm` against the size you expect. Re-running reuses the existing file.
3. `add_component` with the created file, placed near its hole.
4. Mate through the selection:
   - **Concentric:** the hole's cylinder and the bolt shank's cylinder.
   - **Coincident:** the seat face and the underside of the head. Pick the underside with
     `point_on_surface` about 1 mm outside the shank radius, at the head's height from the component box.
     A `normal` filter alone also matches the shank's end face.
   - Before each `add_mate`, check that `total_selection_count` is 2.
5. `check_interference` and explain every hit. Threads are not modelled, so a bolt in a tapped hole shows an
   expected overlap.

## Example: an ISO 7380 M4x10 centred in an Ø4.5 hole of `Housing-1`

```json
load_addin {"name": "toolbox"}
toolbox_part {"action": "create", "part_path": "C:/SOLIDWORKS Data/browser/ISO/bolts and screws/hexagon socket head screws/socket button head screw_iso.sldprt", "size": "M4", "options": {"Length": 10}, "output_folder": "C:/Projects/Housing/Toolbox"}
add_component {"component_path": "C:/Projects/Housing/Toolbox/Hexagon socket button head screw ISO 7380 - M4 x 10.SLDPRT", "x": 0, "y": 45, "z": 70, "unit": "mm"}
select {"by": "geometry", "target_type": "face", "surface_type": "cylinder", "radius": 2.25, "radius_tolerance": 0.2, "component": "Housing-1"}
select {"by": "geometry", "target_type": "face", "surface_type": "cylinder", "radius": 2.0, "radius_tolerance": 0.2, "component": "Hexagon socket button head screw ISO 7380 - M4 x 10-1", "append": true}
add_mate {"mate_type": "concentric", "use_selection": true, "align": 0}
```

The paths are examples. Take sizes and options from `toolbox_part {"action": "sizes"}`.
