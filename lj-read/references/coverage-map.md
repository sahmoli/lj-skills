# Whole-Book Coverage Map & Mechanism Reconstruction (`Book` · `lj-read v5.0`)

Use this contract when reconstructing a complete monograph or substantial book (`genre: book`), binding every structural claim to exact chapter/page anchors and capping excerpt-only material at `status: partial` or `status: hypothesis`.

## 1. Whole-Book Companion Schema (`x → f → f(x)`)

Pair the saved book companion (always outside durable human-only `20_wiki/notes/`) with a matching coverage-map file, and validate both mechanically via `scripts/validate_companion.py <book-companion.md> --coverage <book-coverage.md>` (or `scripts/validate_note.py`).

```markdown
---
type: reading-companion
genre: book
status: complete | partial | hypothesis
material_state: inspected | missing_si_or_code | unocred_or_truncated
book: "Full book title"
author: "Author Name"
source: "Corpus-relative path or verified edition citation"
serves: "Target project or chapter question"
why_read: "Concrete question driving this book reconstruction"
created: YYYY-MM-DD
---

- **x**：Core problem / anomaly the author confronts (with concrete stakes)
- **f**：Runnable conceptual operator, causal mechanism, or discrimination rule
- **f(x)**：Changed judgment, prediction, or research design move produced by applying `f`

# x：作者在处理什么问题
# f：作者怎样回答，机制如何运行
# f(x)：回答之后怎样重新判断或行动
# 读者增量：零点、位移与保留意见
# 迁移与边界
# 资料校准
```

- **Deletion & Two-Way Strip Test for `f`:** State `f` as an operational rule (`discriminating operator × coupling law`), not a chapter-by-chapter table-of-contents summary. Test each candidate component `C_i` by asking: *If `C_i` is deleted, does the reconstruction fail to derive `f(x)` from `x`?*
- **Search-Before-Accuse Across Distributed Zones:** Monographs frequently state caveats in late chapters, appendices, or footnotes rather than the opening manifesto. Search across all five coverage zones before attributing an unqualified thesis to the author.

## 2. Five-Zone Coverage Map Template

```markdown
---
type: book-coverage
book: "Full book title"
status: complete | partial
source: "Corpus-relative path or edition citation"
---

## Coverage zones

- Introduction/front matter: Ch./pp. anchor + problem statement, opponent thesis, and declared method
- Early setup: Ch./pp. anchor + foundational units, definitions, and hard constraints
- Middle mechanism: Ch./pp. anchor + how causal operator `f` runs across cases/derivations
- Late findings: Ch./pp. anchor + empirical/historical corollaries and changed judgments `f(x)`
- Ending/boundaries: Ch./pp. anchor + explicit scope limits, counterexamples, or unresolved tensions

## Candidate components

| ID | Component | Location | Causal role | Delete breaks reconstruction? | Keep in f? |
|---|---|---|---|---|---|
| C1 | Concrete mechanism / distinction | Ch. 3, pp. 74-89 | mechanism | yes | yes |

## Coverage verdict

- Missing zones: none (or explicit list of unread/missing chapters)
- Material status: full text | substantial excerpts | thin/partial
- Safe claim ceiling: verified whole-book reconstruction (only when `full text`) | conditional / partial
```
