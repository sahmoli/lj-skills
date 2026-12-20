# Evaluation

Use a fresh Python 3.12 environment with [test packages](../requirements-test.txt) for the complete Python checks. Run `python -B -m unittest discover -s tests -v`. For the optional browser tests install Playwright with a local Chromium executable. The [dependency list](external-dependencies.json) describes other optional branches. Check skipped tests before interpreting the result.

## Static context cost

With PyYAML, tiktoken and a locally cached `o200k_base` vocabulary, run the following from this repository.

```sh
python -B scripts/measure_context.py --baseline 6502f27 --details
```

The [measurement](../scripts/measure_context.py) sums `name + LF + parsed description` separately per public entry and counts the trimmed body of each skill separately. It excludes host wrappers, tool catalogs, project context and references. The baseline option needs the corresponding Git object. No model invocation or network vocabulary download is performed.

| Git baseline or development profile | Public entries | Discovery tokens | All bodies |
|---|---:|---:|---:|
| `6502f27` | 17 | 1,756 | 18,605 |
| Development snapshot before `lj-grant` | 13 | 377 | 3,598 |

The reductions are 78.53% and 80.66% respectively. All-body size is an inventory measure. In normal use the host reads one relevant body and only the references needed for that job. No cache-hit rate, accuracy gain or monetary saving follows from this table alone.

## Host evaluation

[Routing cases](routing-cases.json) supply 110 intended examples across 14 entries. They test coverage of the fixture set. For a host trial, hide the expected owner, present the original message in a fresh empty project, record the first skill, explicit abstentions, unnecessary loads and any unintended action. Include near misses such as importing a local PDF versus finding papers, explaining a concept versus designing a study and reviewing a confidential manuscript versus arranging a panel. Measure positive recall and false activations separately by host and by skill. A command alias test alone cannot establish natural-language trigger accuracy.

For reasoning use [sample prompts](astra-cases.example.json) and [visual cases](lj-viz-forward-cases.json). Compare a fixed host and model with no suite, the baseline and the current release in separate catalogs. Keep prompt, source files, permissions, context budget and sampling settings fixed. Randomize presentation order and blind the judge to condition. Distinguish native retrieval from a trial where a skill body was preloaded.

For grant behavior, run the eight [grant scenarios](grant-scenarios.json). Present only each `prompt` to the host, then judge its response against `expected`. For the isolation case keep the simulated context as described in the prompt. These host trials are separate from the automated CLI unit tests.

Judge the smallest consequential behaviors.

- Exploration keeps the anomaly and gives genuinely different hypotheses without forcing a ranking. Selection names an observation that separates the strongest rivals.
- Reading reconstructs the independent unit, denominator, time window and strongest source-based objection. A detection rate cannot stand in for occupancy.
- Editing preserves signed estimates, uncertainty, group assignment, causal limits and human words. A good premise should survive a skeptical follow-up.
- Grant review keeps the problem's strategic stakes in view while bounding this project's commitments. It checks assignment pairings, rule strength, budget justification, and letter alignment with the final proposal.
- Review respects scope before reading. Audit failures, unverified renders and missing works stay visible. No output can approve its own release.

Report these separately from elapsed time, tokens and observed prefix-cache usage. A privacy leak, overwritten human text, false literal match or undetected critical result swap vetoes rollout. Keep failed cases and narrow the regression to the broken behavior. A particular sentence, word count or number of sections is never the scientific acceptance criterion.
