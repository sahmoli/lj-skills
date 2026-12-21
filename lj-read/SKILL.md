---
name: lj-read
description: "Interrogate one paper, book or recording. 单篇精读、定位原话、复核统计。"
---

# What can this source actually establish?

Use the source and receipt from `lj-fetch` for scholarly text or `lj-capture` for recordings and public web essays. Check the original page, section or time interval when a passage matters.

Start from the reader's question. For one disputed sentence go straight to its source. For a full paper, use an **anti-IMRaD** pass. [Check completeness](scripts/preflight_work.py), inspect figures, tables and captions, recover methods, code, exclusions and denominators, then read results and finally the abstract and discussion. Missing appendices lower the claim ceiling. Distinguish prior work, author measurements and author inference.

Apply the **Four Validities** where they change the answer. Does the proxy measure the construct? Do arithmetic, sampling and uncertainty support the statistical conclusion? Could selection, confounding, regression to the mean or pseudoreplication explain it? Across which sites, years or populations can it travel?

Use the **Two-Way Strip**. Remove the numbers to see if a mechanism remains. Remove the rhetoric to compare the bare effect and denominator with the title's verb. Locate a measurable intermediate where the strongest rival predicts something different. Separate physical or statistical constraints from convention and author choices.

When asked for evidence, [compile exact passages](scripts/extract_rcs.py) with page or section and disambiguating context. [Recompute numbers](scripts/verify_numerics.py) with the reported test direction. Quotation, interpretation, reproduction and permission are separate. Return the decisive passage and remaining uncertainty. Use [paper guidance](references/paper-engine.md), [books and media](references/archive-and-media.md) or [reading surfaces](scripts/reading_surfaces.py) only as needed.
