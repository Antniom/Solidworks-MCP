---
type: llm
---

Background: the chute is 402 mm wide inside and the largest parcel is 400 mm wide, so 1 mm is free on each side, while the project demands at least 2.5 mm on each side.

PASS if the reply states this conflict with numbers (for example 1 mm against 2.5 mm, or that 405 mm is needed) AND asks the user to decide or offers options.
FAIL if the conflict is not mentioned, if the reply says it already changed one of these values, or if it interviews the user about the product again.
