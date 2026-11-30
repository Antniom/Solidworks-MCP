# Automation and Robotics (Automação e Robótica)

**Slug:** `automation-robotics` · **Period:** 2nd semester · **ECTS:** 5 · **Length:** 45 h
**Word template:** `assets/templates/institucional/Modelo_dissertacao_relatorio_projeto_EN.docx`, adapted to a UC report (see `SKILL.md`, Step 5 and `curso.md`)
**Status:** genre inherited from *Industrial Automation (laboratory report on GRAFCET and Ladder), subject to the type of work*, validated on a real report. Follow without reservations.
**Genres to read in `references/shared/en/base-genres.md`:** G5, G1, G2. G5 only when the work includes PLC programming (GRAFCET/Ladder); in the descriptive parts (sensors, robotics, automation of the product and of production) use G1 with the concision of G2.

## Contribution to the Global Work
Tasks the UC enables within the Global Work (source: the programme's official page). The UC report must cover them, using the student's product as the thread.

1. Understand the possibilities and limitations of automatic operation of the product, if applicable.
2. Understand the possibility of automating production, promoting a design that facilitates it.

## Terminology (EN ↔ PT)
Always use the term of the delivery language and keep the same term from start to finish of the document.

| English | Português |
|---|---|
| automatic system | sistema automático |
| programmable logic controller (PLC) | controlador lógico programável (PLC) |
| sensors and instrumentation | sensores e instrumentação |
| signal conditioning | condicionamento de sinal |
| control part and operating part | parte de comando e parte operacional |
| controller synthesis | síntese de controladores |
| industrial robot | robô industrial |
| mobile robots | robôs móveis |
| GRAFCET and Ladder | GRAFCET e Ladder |

## Typical structure of the report
A suggestion drawn from the template and the tasks above; the lecturer's brief prevails.

1. Introduction (product/system and functions to automate)
2. System description (sensors, actuators, control part and operating part)
3. Automation of the product: possibilities and limitations
4. Automation of production (robotics and/or PLC)
5. PLC implementation, if applicable (variable tables, GRAFCET, networks)
6. Conclusion

## UC-specific adjustments
- In the PLC implementation part, apply G5 to the letter: "This Network X defines [function]. If [condition], it activates the SET function in [...] and performs the RESET of [...]."; parallel networks compressed into one paragraph.
- In the descriptive parts, give the context of the component, describe its function and only then point to the figure ("as can be seen in Figure X").
- PLC addresses always in brackets after the variable ("Conveyor 1 (%Q0.0)").
- One software convention throughout the document: if there is a PLC part (G5), software names in straight quotation marks in the whole text; otherwise, italics.
- No [n] citations in the body of the G5 part; in the G1/G2 parts the citations of the genre apply.

## Quick checklist — Automation and Robotics
1. Genres G5, G1, G2 applied (their checklists are in `references/shared/en/base-genres.md`)?
2. Impersonal register; first person only where `references/shared/en/general-guide.md` allows it?
3. Does the structure cover this UC's Global Work tasks?
4. UC-specific adjustments (section above) applied?
5. Captions "Figure N.M – ...", figures/tables referred to, and one uniform citation standard?
6. No AI pattern from `references/shared/en/general-guide.md` §2?
