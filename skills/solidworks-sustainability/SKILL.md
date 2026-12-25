---
name: solidworks-sustainability
description: >-
  Life cycle assessment (LCA) of a part with SOLIDWORKS Sustainability through the `solidworks` MCP server: carbon
  footprint, energy, air acidification and water eutrophication per life cycle stage, material, process, region,
  transport and end-of-life inputs, baseline versus optimised variants, and the Sustainability report. Use for any
  request about the environmental impact of a SolidWorks part, e.g. "carbon footprint of this part", "run an LCA",
  "sustainable design", "which material is greener", "sustainability report", or in Portuguese "pegada de carbono",
  "análise do ciclo de vida", "ACV", "impacte ambiental".
---

# Life cycle assessment (SOLIDWORKS Sustainability)

> **First SolidWorks request of the session:** call `plugin_updates {"action": "status"}` once. If its state is `ask_user`, ask the user in one short question whether to turn on automatic updates for the SolidCADWorks plugin, then call it with `"enable"` or `"decline"` and carry on. For any other state, say nothing about updates.

One tool, `sustainability`, works on the active part. It must be saved and be the only open document. Never call
`load_addin` for it: the tool opens the add-in itself, and loading it first leaves its API empty until a restart.

**One part at a time:** open, assess, save, close, then open the next. SolidWorks crashed when a second document was
opened after an assessment, and its pane can read and change the wrong document when two are open. Inputs are stored
in the part, so work on a copy if the original must not change.

## Workflow

1. `{"action": "status"}`: is the API available, and is Word running (it blocks docx reports)?
2. `{"action": "list_options", "material_class": "Plastics"}` or `"query": "304"`: exact material names, the
   processes each allows, and their default energy use and scrap rate.
3. `{"action": "set_inputs", "inputs": {...}}` with only the values to change. Give material, process, regions and
   transport in one call: a new material or process resets energy, scrap and recycled content, and a new region
   resets transport.
4. Read the result: `refused` (SolidWorks did not keep it), `changed_as_side_effect`, `notes`, and `mass_kg`.
5. `{"action": "results"}` recalculates and returns the impacts with units.
6. `{"action": "save_report", "filepath": "C:/.../report.docx"}` (or .csv, .xml), then `save_document`.

```json
sustainability {"action": "set_inputs", "inputs": {"material_name": "ABS", "process": "injection_mold", "manufacturing_region": "europe", "use_region": "europe", "transport_km": {"truck": 500}, "end_of_life_pct": {"recycled": 30, "incinerated": 20, "landfill": 50}, "built_to_last": 10, "duration_of_use": 10}}
```

## Reading and reporting the results

- **Compare like with like:** same regions, transport, end of life and durations in every variant.
- **Durations:** impacts cover `duration_of_use` / `built_to_last` parts. Keep them equal for one part.
- **Mass** comes from the CAD volume and the material chosen here, not from the part's SolidWorks material
  (`set_material`). Print infill is not known to it.
- **3D printing:** PLA, PETG and a printing process are not in the database. Use a stand-in (e.g. PET, extrusion,
  with `electricity_kwh_per_kg` from a source) and name it as a stand-in in the report.
- **Recycled content** is fixed for many materials (ABS, PP Copolymer, 1060 Alloy). Do not report a refused value.
- **No transport** cannot be entered: the tool uses 0.001 km by truck and says so.
- State the method (`impact_method`, CML or TRACI) and that the database is from 2014.
- **docx** needs Microsoft Word closed. Ask the user to save and close it; never close it yourself. Otherwise use csv.
