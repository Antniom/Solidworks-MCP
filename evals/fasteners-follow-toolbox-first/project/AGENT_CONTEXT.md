# ReturnBox — Project Context for CAD Agents
## 0. How to use this file
Read fully before modelling. Tags: [USER] beats [DESIGN] beats [RENDER]/[REF]; [VERIFY] = model as written and list it in your report. Decisions go to DECISIONS_LOG.md (CAD-nnn).
## 1. Product identity and purpose
Freestanding parcel return box for shop floors. Prototype for a pilot.
## 3. What the product must physically do
The user drops a parcel through the chute; it falls into the bin. The bin slides out to the front for emptying.
## 4. Modelling brief
mm. Origin: floor, centre of the cabinet. X right, Y up, Z to the front. Folders: one per module.
## 5. Overall dimensions and stack-up
| Item | Value | Tag |
|---|---|---|
| Cabinet outer width | 600 | [USER] |
| Largest parcel width | 400 | [USER] |
| Cabinet outer height | 1450 | [USER] |
## 6. Cabinet
Sheet steel 1.5 mm. CAB-001 body, CAB-002 back. Back joined with 8 x ISO 4762 M6x16 and ISO 4032 M6 nuts.
## 7. Chute
| PN | Part | Material | Key data |
|---|---|---|---|
| CHU-001 | Chute duct | sheet steel 1.5 | inner width 410 [USER], length 380, centred on X = 0 |
Interface: bolts to the cabinet top panel at Y = 1300.
## 8. Bin
BIN-001 bin body, HDPE. Outer width 520 [DESIGN].
## Clearance and function checks that must pass
1. Falling parcel: at least 2.5 mm free on each side of the largest parcel inside the chute [USER].
2. Bin slides out without contact.
## Build order and TRACKLIST
| # | Module / step | Folder | Status | Evidence | Notes |
|---|---|---|---|---|---|
| 1 | Cabinet | Cabinet | in progress | body and back modelled | |
| 2 | Chute | Chute | todo | | |
| 3 | Bin | Bin | todo | | |
| 4 | Top assembly | (project root) | todo | | |
## Open questions
- Q1: colour of the cabinet
