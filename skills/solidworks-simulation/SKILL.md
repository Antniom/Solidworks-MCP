---
name: solidworks-simulation
description: >-
  FEA in SolidWorks Simulation through the `solidworks` MCP server: static, frequency, buckling and thermal
  studies, study materials, fixtures, force and pressure loads, meshing, solving, and reading von Mises stress,
  displacement and factor of safety. Use for any request to check strength or stiffness of a SolidWorks part,
  even without the word FEA, e.g. "stress analysis", "will this bracket hold 500 N", "factor of safety",
  "how much does it bend", "show the FEA results", or "análise de tensões", "simulação estática". Also internal fluid
  flow with Flow Simulation (CFD), e.g. "pressure drop through this manifold", "simulação de escoamento".
---

# SolidWorks Simulation (FEA)

> **First SolidWorks request of the session:** call `plugin_updates {"action": "status"}` once. If its state is `ask_user`, ask the user in one short question whether to turn on automatic updates for the SolidCADWorks plugin, then call it with `"enable"` or `"decline"` and carry on. For any other state, say nothing about updates.

The tool schemas list every argument. This file covers how the tools pick faces, which units they use, and
how to judge the result.

Related skills: modeling → `solidworks-modeling`; dialogs, add-in loading, a stuck solve →
`solidworks-diagnostics`. `execute_code` is consent-gated. Use it only for study types or loads no tool
provides.

## How fixtures and loads find their face

`add_study_fixture` and `add_study_load` resolve the face themselves. **They ignore anything selected
beforehand with `select`.** Name the face in the call with one of these:

- `face_point: [x, y, z]`: a point on the face, in the call's `unit` (default mm). This is the most reliable.
  Read the coordinates from `inspect_model` (bounding box) or `list_topology {"kind": "faces"}`.
- `direction`: the outermost face whose normal points that way (`"left"` = −X, `"right"` = +X,
  `"bottom"` = −Y, `"top"` = +Y, `"back"` = −Z, `"front"` = +Z).
- `face_name`: a named face or entity.

For a **force** load, `direction` is also the force direction ("bottom" pushes towards −Y). So give the
face with `face_point` and the direction separately. With `direction` alone, the same word picks the face
and the force direction, which is rarely what you want. If no directional reference can be found, the tool
falls back to a force normal to the face. Pressure always acts normal to the face.

Fixture types: `fixed` (all DOF), `immovable` (translations only), `roller`, `hinge`, `symmetric`.

## Popups during a solve

The solver can stop and ask. The call then returns `swModalDialogBlocking` while the solve waits.
"Excessive displacements detected" means that the model moves more than small-displacement theory allows:
too few supports, a load that is too large, or a part that really bends that much.
- **No** finishes with the small-displacement result. Use it to look at the deformed shape, not to report.
- **Yes** solves again with large displacements. Use it only when the supports are right.
- **Cancel** stops the solve. Use it when the supports or the load are wrong, then fix them. A second popup, "Failed", follows: press OK.

If you already know that the part bends a lot, pass `"large_displacement": true` to `mesh_and_run_simulation`
and the question does not come up.

Tell the user which one you chose and why. After `dismiss_dialog`, wait for `inspect_dialogs` to report
`finished_call` before you read the results.

## Units and defaults

- `add_study_load` defaults to `load_type: "pressure"` in `N/m^2`. For a force, pass `"load_type": "force"`
  and `"unit": "N"` explicitly.
- Pressure units: `N/m^2`, `Pa`, `psi`, `MPa`. Force units: `N`, `lbf`.
- Results come back in MPa (stress) and mm (displacement).

## Workflow

1. The part must have a material. Use `set_study_material` (e.g. `"AISI 1020"`, `"6061-T6"`); the factor
   of safety depends on it.
2. `create_simulation_study`, then fixtures, then loads.
3. `mesh_and_run_simulation`. It uses parabolic (10-node) tetrahedra. Set `element_size_mm` to about a third
   of the thinnest wall, or leave it to the automatic size.
4. `get_simulation_results`: `von_mises_stress_mpa` and `resultant_displacement_mm` (each with `max`,
   `min` and the node), plus `sanity_check`. The factor of safety is yield strength / max stress.
5. Show the result with `show_fea_results` (pass `yield_strength_mpa` if you know it; otherwise it is read
   from the study material). In clients with MCP Apps the user gets the result plot, stress, displacement,
   factor of safety with a pass/low-margin/yields badge, a linear "what if the load changes" slider, and a
   Re-solve button with an element-size field. Elsewhere the same numbers come back as text. Never call
   `fea_action` yourself: it belongs to the view. A message starting "FEA results for study" comes from its
   **Send to agent** button: review the numbers against the requirements and suggest changes.
6. Sanity-check before reporting:
   - Compare the displacement with a hand estimate (cantilever: δ = F·L³ / (3·E·I)). If it is off by 10×,
     a fixture or load landed on the wrong face; re-read the `target` each call reported.
   - Stress peaks at sharp re-entrant corners are mesh singularities. Report them as such rather than as
     the part's real stress.
   - For ductile metals, the part passes when σ_max ≤ σ_yield / FOS_target. FOS ≥ 1.5 is a common static
     target; ask the user if they have their own.

## Example: 200 × 20 × 20 mm steel cantilever, root at x = 0, tip at x = 200, 500 N downward at the tip

```json
create_simulation_study {"study_name": "Cantilever", "study_type": "static"}
set_study_material {"material_name": "AISI 1020"}
add_study_fixture {"fixture_type": "fixed", "face_point": [0, 10, 10]}
add_study_load {"load_type": "force", "value": 500.0, "unit": "N", "face_point": [200, 10, 10], "direction": "bottom"}
mesh_and_run_simulation {"element_size_mm": 4.0, "tolerance_mm": 0.2}
get_simulation_results {}
show_fea_results {"yield_strength_mpa": 351.6}
```

Hand check for this beam: I = 20⁴/12 ≈ 13 333 mm⁴, E ≈ 200 000 MPa, so δ ≈ 500·200³ / (3·200 000·13 333)
≈ 0.5 mm, and σ = M·c / I ≈ 500·200·10 / 13 333 ≈ 75 MPa.

## More loads and results
`fea_setup`: gravity (direction, value), torque (faces, axis, N*m), centrifugal (axis, rpm), remote_load
(faces, `point` where it acts, `force` N, `moment` N*m, distributed or rigid), bearing_load (cylindrical faces,
`direction` across the axis, value N; adds a coordinate system to the part), global_contact
(bonded / no_penetration / free), contact_set (faces, targets); results of run studies: `frequencies`
(Hz per mode) and `buckling_factors` (< 1 buckles).

## PC short of memory
When little RAM is free, the first mesh/solve or large open is not started and the message says so: tell the user,
suggest closing programs or `restart_solidworks` after saving, and repeat the call to run it anyway. Cheaper runs:
bigger elements, `"quality": "draft"`, `"solver": "iterative"`; assemblies open lighter with `open_document`
`"load_mode": "lightweight"`.

## Internal flow (Flow Simulation)

`flow_simulation` needs the Flow Simulation add-in (it loads it) and a saved model. Internal flow of water or air only.

1. Close the flow space: every opening needs a solid lid that touches all round. Conditions go on the lid's **inner** face.
2. `{"action": "create_project", "name": "Flow1", "fluid": "water"}`.
3. One `add_condition` per opening, value in SI: `{"action": "add_condition", "condition": "inlet_volume_flow", "value": 0.0004, "faces": [{"face": [0, 0, 5]}], "name": "In"}`, then a pressure (`static_pressure`, atmospheric without `value`) at the outlet. Pressures are absolute.
4. `add_goal` for each number wanted, before the run: `static_pressure` at the inlet and outlet gives the pressure drop.
5. `{"action": "settings", "mesh_level": 3}` (start low; raise it and run again until the goals stop changing), then `run`.

- Mass and volume flow out of the space are negative. Compare inlet and outlet flow: they must balance.
- A force goal on a wall is relative to the 101325 Pa reference, not absolute.
- After changing the model, call `run` again: old results stay readable but belong to the old geometry.
- The tool turns off the project's automatic rebuild, because its dialogs block SolidWorks after every model change.
