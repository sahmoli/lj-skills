# First-Principles Pedagogy & Story-Architecture Engine (`lj-slides`)

> **Core thesis (3Blue1Brown + Cognitive Science + Juan's R1–R5):**
> Disconnected slides fail when they switch context *without a visible relation bridge* (a well-anchored static pair can still preserve continuity!).
> Bad interactive decks fail in the opposite way: cramming 4–5 sub-models into a simultaneous multi-panel dashboard, or forcing Prezi-style gratuitous zooming across unrelated conceptual domains.
> **Holistic understanding comes from recoverable global topology ("全貌"); effortless progression comes from connected inferential steps ("一层层台阶"). The unit of design is ONE learner judgment shift.**

---

## 1. The Empirical & Pedagogical Spine (With Honest Boundary Conditions)

Every decomposition decision in `lj-slides` traces back to verified cognitive & educational frameworks — including their **boundary conditions** so we never over-apply motion or interaction:

| Principle / Framework | Core Mechanism for Courseware | Honest Boundary Condition (When NOT to Force It) |
| :--- | :--- | :--- |
| **Grant Sanderson / 3Blue1Brown** (*Meaning Before Formalism*, *Re-Invention*) | Put concrete phenomenon, visual intuition, and cognitive friction *before* definitions or equations. Let the formal symbol arrive as shorthand for a pattern the learner already sees. | Do not invent cute analogies that distort domain physics; use real domain objects first. |
| **Juan's 9-Step Re-Invention Cycle (`A → I`)** (`lj-slides Engine A teaching spec` §0) | `A Concrete puzzle → B Minimal visual model → C Vary one dimension → D Notice pattern/invariant → E Prediction pause → F Formal term/equation → G Boundary/counterexample → H Unscaffolded transfer → I Retrieval`. Lock **`D → E → F`** (`ROOT C2`). | For brand-new unfamiliar mechanisms, orient with a worked example or contrasting case *before* asking for prediction — never turn `E` into blind guessing. |
| **Mayer (CTML) & Sweller (CLT — Transient Information Effect)** | Dual channels (visual + spoken) have narrow working memory; animations vanish rapidly (*transience*). Fix via **Segmenting** (discrete beats), **Signaling** (focus/dim), **Spatial Contiguity** (direct labels on objects, zero legend hunting), and **Persistent Anchors** (keep key prior states visible or dockable). | Less text is not always better if meaning becomes cryptic; teacher pressing `Next` is *instructor pacing*, not yet full learner self-pacing or mastery (Hasler, Kersten & Sweller 2007). |
| **Marton (Variation Theory)** | Discernment requires **variation against a background of invariance**. Distinguish *actively manipulated controls*, *necessary causal consequences* (e.g., exposure changing both electrons & DN), and *held invariants* (e.g., display stretch varies `40 → 68` while stored `10,154` and `0.08` stay visibly pinned). | After single-dimension discernment is secured, cross-case variation is still needed for generalization; never hide a causal consequence as a violation. |
| **Scaffolding, Worked-Example Fading & Expertise Reversal** (*Wood, Bruner & Ross 1976; Renkl; Kalyuga et al. 2003*) | Engineer **cognitive staircase** granularity ("每步够小、没有废话") by making each beat one identifiable shift in learner judgment, fading intermediate steps once the audience can predict them. *Inferential distance* (Yudkowsky) & *throughline from familiar bricks* (Chris Anderson / TED) are practical speaker heuristics for catching hidden jumps. | **Expertise Reversal Effect**: there is NO universal fixed step size — over-explaining already mastered steps bores or impedes knowledgeable audiences. Offer a clean core route + skippable micro-steps rather than infinite granularity. Cut *non-functional* repetition, NEVER *integrative* anchors! |
| **Elaboration Theory (Epitome), Visual Momentum & Event Segmentation** (*Reigeluth & Stein 1983; Woods 1984; Zacks & Tversky 2001/2007*) | Build **whole-picture ("全貌") mental models** via an initial simplest-complete *Epitome* (not a bullet table of contents), zoom/elaborate within bounded mechanism clusters while preserving landmarks (*Visual Momentum*), and synthesize back to the whole. | Reigeluth's *zoom lens* is an **analogy**, NOT a mandate for continuous Prezi camera zooming. When the explanatory goal or quantity domain genuinely shifts, a **deliberate clean cut with an explicit relation bridge** beats a forced camera ride. |
| **Schwartz & Bransford (1998) — *A Time for Telling*** | Carefully chosen **contrasting cases** sharpen perception so the subsequent formal explanation lands with maximum insight. | Contrasting cases *prepare* a concise, rigorous explanation — they do not justify withholding explanation indefinitely. |
| **Fyfe et al. (2014) — Concreteness Fading & Bret Victor (*Ladder of Abstraction*)** | Move fluidly from concrete real observations (`Z0/Z1`: real Suzhou image, real ground check point) → schematic visual model (`Z2`: LUT curve, scatter axis) → formal equation (`Z3`), stripping irrelevant surface noise while preserving exact correspondence. | Not every topic must strictly start concrete-to-abstract; sometimes stepping *down* the ladder from an abstract equation to a concrete interactive instance resolves a misconception faster. |
| **Tversky, Morrison & Bétrancourt (2002); Berney & Bétrancourt (2016); Ploetzner et al. (2021)** | **Congruence Principle**: graphic structure & motion must match conceptual structure. **Apprehension Principle**: motion must be slow, clear, and perceivable. | **Static beats animation** when the task is comparing static spatial configurations rather than tracking dynamic change or cross-view identity. Never animate just to look dynamic. |
| **Ainsworth (2006) — DeFT Multiple Representations** | Pair two views **only** when they serve a clear DeFT role: *complementary* information, *constraining* misinterpretation, or *constructing* deeper abstraction — and bridge the translation gap visually (linked selection, identical color/position identity). | Never throw 4 views on screen at once "for completeness." Keep one dominant focus unless side-by-side comparison is the exact inference of the beat. |
| **Chi & Wylie (2014) — ICAP** | `Passive (watching)` < `Active (clicking/dragging)` < `Constructive (predicting & justifying)` < `Interactive (debating/defending)`. Clicking a slider alone is *Active*, not *Constructive*. | Always pair a manipulation with a visible prediction prompt or transfer question (e.g., fresh class with scaffolds removed). |

---

## 2. How to Decompose a Complex Mechanism Into Beats (Step 0 — Before Coding!)

Never split by code modules (`Canvas view` vs `SVG chart`) or dump an entire pipeline onto one crowded screen. Audit the **edges between sub-parts BEFORE designing individual beats**:

1. **Name the exact misconception** (1 sentence): What do students currently confuse or fail to connect? (e.g., *"Students think brightening a dark satellite image changes the stored pixel numbers or reflectance."*)
2. **Draw the Global Topology / Epitome (1 Compact Typed-Edge Map — Required BEFORE Beats!)**:
   - Sketch the simplest complete system showing how sub-parts connect, explicitly typing every major edge:
     - **Causal (`因果`)**: physical signal drives detector response;
     - **Transform (`表示变换`)**: raw count → stored DN → calibrated physical reflectance;
     - **Part–Whole (`部分—整体`)**: one 30 m pixel `P` belongs to a `320×240` raster of independently measured pixels;
     - **Aggregation (`多对一聚合`)**: all raster pixels tally into histogram bins (`P` contributes **`+1`** to its bin — NEVER morph a single pixel into a bar!).
   - Revisit this Epitome at opening, cross-cluster handoffs, and closing (do **NOT** permanently clutter every beat with a mini-dashboard).
3. **Write the Cross-Boundary Handoff Table (1 Row Per Act / Quantity-Domain Shift — 5 Fields)**:
   Whenever a deck crosses an Act, representation, or quantity-domain boundary, write one explicit row BEFORE authoring beats:
   - `From → To (Edge Type)`: e.g. `Single pixel → Raster (Part–Whole)` · `Raster → Histogram (Aggregation)`
   - `Surviving Identity / Mapping Rule`: exact survivor ID (`P = Park (row 135, col 207, DN 10,154)`) or explicit many-to-one rule (`bin(P) += 1`)
   - `Quantity Domain & Invariants`: exact values, units, valid sample set, and what changes vs stays locked
   - `Transition Choice & Justification`: `shared-element`, `spatial zoom/un-tilt`, or `clean cut` — proving why it honestly reflects that edge (never hide two different edge types inside one flashy morph!)
   - `Landing Question & Global Orientation`: what the learner can now answer and how they see where they stand in the whole
4. **Choose the Persistent Anchor (Physical Honesty: Correspondence ≠ Same Entity)**:
   - Keep **ground location / pixel / sample identity** continuous across beats. **NEVER** morph physically distinct entities into each other (light stops at silicon — never morph a photon into an integer; a pixel adds `+1` to a bin — never morph a pixel into a histogram bar).
5. **Write the Beat Contract Table (Required for the 2–3 Hero moments!)**:
   Every beat row fills 7 short fields: `Beat # | Inference to Change | Quantity & Unit | Manipulated / Causal / Invariant | Persistent Anchor | Learner Prompt / Action | Self-Contained Resting State`.
6. **Enforce Staging Budget (`1 Hero Focus` Default; `2 Linked Views` Only for Comparison)**:
   - Default to **ONE hero visual occupying `65%–75%` of open warm paper**; let prior stages recede into a borderless low-contrast context anchor (`opacity ~0.20–0.28`) or dock cleanly (`Stage → Dock`).
   - Use **2 side-by-side views** *only* when direct simultaneous comparison is the exact inference of the beat (Ainsworth DeFT).

---

## 3. Sequencing Rules for Live Classroom Delivery

- **One intellectual shift per click (`→`) + Indefinite Teacher Dwell**: Never auto-play a multi-stage movie that talks over the teacher. Size visible motion by role (see `motion-choreography.md` §3 — never force a uniform `0.6–1.4 s` across unrelated motion types) and **hold the settled resting state indefinitely until the teacher advances** (self-paced mode provides pause/replay/seek).
- **Two-Still Comprehension Check**: Every cross-boundary handoff must remain intelligible even as two adjacent static stills (with shared landmarks & explicit mapping) — animation clarifies an already honest relation, never substitutes for one.
- **Predict before revealing (`E → F`)**: At the turning point, stop with prerequisites visible and outcome withheld. Give a 1-line italic serif prompt on screen or in `N` notes so the room commits before `→` reveals the result.
- **Unscaffolded transfer (`H`)**: After the guided reveal, test one fresh case with highlights removed (or click a different pixel/class live) to verify transfer.
- **Cover-the-Text Test (`遮字测试`)**: Hide headlines and prose. Can a colleague still trace what changed, what stayed invariant, and where this beat sits in the whole? If not, fix the visual topology before polishing copy.
