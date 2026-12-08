---
name: solidworks-purchased-parts
description: >-
  Default handling of standard and bought parts in SolidWorks work: bolts, screws, nuts, washers, pins,
  inserts, bearings, bushings, motors, sensors, springs and other catalogue items. Checks whether the
  SolidWorks Toolbox is installed and takes standard hardware from it; otherwise asks the user whether to
  download the parts (TraceParts or the maker) or have them modeled from the standard. Only the holes, seats
  and envelopes the parts need are modeled by default. Use whenever a design, part or assembly needs such
  items, e.g. "add M8 bolts to the flange", "it needs a 6204 bearing", "what fasteners does this need", "put
  screws in these holes", "model a DIN 933 M8x40 bolt", "lista de parafusos", "rolamento".
---

# Standard and purchased parts: Toolbox first, then download or model

> **First SolidWorks request of the session:** call `plugin_updates {"action": "status"}` once. If its state is `ask_user`, ask the user in one short question whether to turn on automatic updates for the SolidCADWorks plugin, then call it with `"enable"` or `"decline"` and carry on. For any other state, say nothing about updates.

Fasteners, bearings and other catalogue parts are bought, not designed. Always **model what is yours**: the
holes, counterbores, threads (as tap-drill holes), seats, shoulders and clearances the part needs, sized to the
standard. Then get the parts themselves in this order:

1. **Check for the Toolbox.** Call `load_addin {"name": "toolbox"}` once per session (code 2 = already
   loaded). If it loads, take every standard part the Toolbox library has (ISO/DIN/ANSI bolts, screws, nuts,
   washers, pins, standard bearings) from it with `solidworks-toolbox`. No need to ask first.
2. **No Toolbox, or the part isn't in it** (maker-specific bearings, motors, sensors, guides…): ask the user
   in one short question whether they want to **download** the CAD or have the part **modeled**.
   - **Download:** write the list below; once the files are downloaded, insert them with `add_component`
     (see `solidworks-assemblies`). A STEP is imported once, and a native copy is saved next to it.
   - **Model:** see *Modeling a standard part* below.
3. If the user already said what they want ("model the nut", "we can't download CAD", "use the Toolbox"),
   do that without asking.

## Modeling a standard part

There are no built-in dimension tables. Look up the governing standard for the exact size: search the web
for the norm's dimension table (e.g. "ISO 4032 M16 dimensions", "DIN 2573 DN50 PN6 dimensions") and use a
reliable source (the standard itself, a maker's catalogue such as Bossard, Würth, Fabory, or a recognised
engineering reference). Cite the source and the values used in the chat (and in the part's custom
properties: `Standard`, `Designation`, `Source`). Then model it with `solidworks-modeling`:

- Nominal values, not tolerance limits. Threads are cosmetic: major diameter for bolts, minor (tap-drill)
  diameter for nut bores.
- Hex parts: a revolved or extruded hexagon across flats `s`, with the 30° chamfer on the corners (a revolved
  cone cut). Bolts: head height `k`, shank `d`, thread length `b` from the standard.
- Name the file by its designation, e.g. `ISO 4032 - M16.SLDPRT`, and check the result with `inspect_model`
  against the table (across corners `e`, height, mass).

## Choosing the parts

- Pick the designation from the standard: ISO / DIN number, size, length, property class or grade, finish.
  A bolt length should leave 1–3 thread pitches past the nut. In a tapped hole, the engagement should be at
  least 1 × d in steel or 1.5–2 × d in aluminium.
- Size the modeled holes to the same standard, and say which hole each part goes in:
  - clearance holes ISO 273 medium (M6 → Ø6.6, M8 → Ø9, M10 → Ø11);
  - tap-drill holes for tapped threads (M8 → Ø6.8);
  - bearing seats to the bearing's bore and outside diameter with the fit stated (e.g. housing H7, shaft k6).
- Bearings, motors, sensors and similar parts need the exact maker part number. If the user hasn't given
  one, propose one and mark it `[VERIFY]`; don't invent part numbers.
- No CAD available for a part? Model a simple envelope (outer size plus mounting features) named
  `BUY_<Maker>_<PartNo>_ENVELOPE` with custom property `Envelope = Yes`, and say so in the list.

## The list

Write it as a Markdown file next to the model, or as `FASTENER_LIST_<module>.md` in the bought-parts or module
folder of a `solidworks-project` project. Also show it in the chat. Name the file `PURCHASED_PARTS_<assembly or part>.md`.
Use this template:

```markdown
# Purchased parts — <assembly or part>

| # | Part | Designation | Material / class / finish | Qty | Where it goes | Modeled interface | Where to get the CAD | CAD status |
|---|---|---|---|---|---|---|---|---|
| 1 | Hex bolt | ISO 4017 M8×30 | Steel 8.8, zinc plated | 4 | Flange to housing, PCD 90 | 4 × Ø9 clearance holes | TraceParts: "ISO 4017 M8x30" | to download |
| 2 | Hex nut | ISO 4032 M8 | Steel 8, zinc plated | 4 | Under flange | — | TraceParts: "ISO 4032 M8" | to download |
| 3 | Deep-groove ball bearing | SKF 6204-2RSH [VERIFY] | — | 2 | Shaft Ø20 k6 in housing Ø47 H7 | Bearing seat Ø47 H7, shoulder Ø26 | SKF product page or TraceParts: "SKF 6204-2RSH" | to download |
```

- **Where to get the CAD:** give a search term for TraceParts (traceparts.com) or the maker's site (SKF,
  NSK, Misumi, McMaster-Carr, Bossard, Würth, or the motor or sensor maker). Don't invent URLs.
- **CAD status:** one of `to download`, `downloaded: <path>`, `inserted`, `envelope`.
- Group identical parts on one row. Total the quantity per assembly.

Don't download files yourself unless the user asks you to, and then tell them the file name and source
first.

## After the user downloads

1. Ask the user where they saved the files (or find them in the project's bought-parts folder, as recorded in
   its `AGENT_CONTEXT.md`).
2. Insert each part with `add_component` and mate it into its hole or seat.
3. Run `check_interference` (threads are not modeled, so a bolt in a tapped hole overlaps as expected).
4. Update the CAD status column.
