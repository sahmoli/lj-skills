# Field Foundations Graph Schema & Epistemic Rules (`lj-concept (Mode B)`)

## 1. Five Node Types (Never Flatten Everything into "Axioms")
Most empirical sciences (ecology, biology, psychology, social science) are **not** Euclidean axiom systems. Classify every node honestly:
- `commitment`: ontological, methodological, or scale-choice premise (e.g., methodological individualism, open vs closed system boundary).
- `definition`: stipulative or operational construct (`N(t)`, Hutchinsonian niche hypervolume).
- `principle`: formal theorem, conservation law, or wide-scope mechanistic regularity (Lotka-Volterra accounting, Price equation, Bayes' rule).
- `empirical_anchor`: replicated empirical pattern constraining which principles apply in nature (species–area scaling, metabolic allometry).
- `result`: derived consequence, theorem, or testable prediction.

## 2. Typed Directed Edges & `AND` vs `OR` Support
- **Edge `relation`:**
  - `deductive_entailment`: conclusion follows strictly once joint premises hold (must specify all `joint_premises` — omitting a load-bearing assumption like constant environment or closed population is a derivation bug).
  - `mechanistic_generation`: lower-level process produces upper-level pattern under stated boundary conditions (`breakdown_condition` mandatory!).
  - `empirical_constraint`: observed phenomenon rules out or narrows candidate models.
  - `contested_crux`: active disagreement where two rival camps diverge on a named assumption or observation.
- **`AND` vs `OR`:** List joint prerequisites together inside `joint_premises: ["N1", "N2"]`; represent alternative derivations as separate edge objects targeting the same `to` node.

## 3. Canonical JSON Representation (`validate_foundations.py`)
```json
{
  "schema_version": "lj-concept (Mode B)/v3",
  "field": "Metapopulation Ecology",
  "scope_note": "Classical patch-occupancy core (Levins 1969 -> Hanski 1998); omits explicit eco-evolutionary rescue.",
  "nodes": [
    {"id": "C1", "type": "commitment", "label": "Discrete habitat patches in a non-breeding matrix"},
    {"id": "D1", "type": "definition", "label": "Patch occupancy fraction p(t) in [0, 1]"},
    {"id": "P1", "type": "principle", "label": "Colonization-extinction balance dp/dt = c p (1 - p) - e p"},
    {"id": "R1", "type": "result", "label": "Non-trivial persistence threshold c > e -> p* = 1 - e/c"}
  ],
  "edges": [
    {
      "id": "E1",
      "relation": "deductive_entailment",
      "joint_premises": ["C1", "D1", "P1"],
      "to": "R1",
      "breakdown_condition": "Fails under finite patch count demographic stochasticity, rescue effect e(p), or spatially localized dispersal."
    }
  ],
  "open_controversies": [
    "When continuous habitat gradients make discrete patch metapopulation models misleading relative to spatially continuous demography."
  ]
}
```
