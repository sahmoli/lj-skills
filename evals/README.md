# Evaluation environment

Run deterministic checks in a fresh Python 3.12 virtual environment using
`requirements-test.txt`. Do not mix binary packages from another Python version
through `PYTHONPATH`.

`run_astra_ab.py` is the behavioral harness. It makes real `codex exec` calls and
therefore requires existing Codex authentication. It disables the caller's global
skill catalog per run, uses read-only ephemeral sessions, and installs isolated
physical copies for each condition. A is no LJ guidance, B is the 20-entry baseline,
and C is this repository's full 10-entry profile. Native catalog probes verify the
exact discovered count. The default task mode preloads the one relevant skill body
because this host's read-only policy blocks a model from opening even catalogued
skill files; this is explicitly a controlled body ablation, not a native end-to-end
claim. `--task-mode native` is available on hosts where catalogued bodies are
readable. The harness records raw JSONL, final text,
catalog probes, model settings, and exit status. Scientific acceptance remains a
blind human or independent-model judgment; the harness does not score its own prose.

Create an immutable checkout of baseline commit `6a426817ebcf41a47e6cc0a6b0c4d2c634b4a0a3`,
then run, for example:

```powershell
python evals/run_astra_ab.py `
  --cases evals/astra-cases.example.json `
  --baseline ./lj-skills-baseline `
  --output ./astra-results
```

The cases file has a `cases` array whose items contain stable `id` and `prompt`
fields. Preload mode requires each B/C id to have an explicit entry in
`CASE_SKILLS`; this prevents a missing mapping from silently becoming a no-skill
run. `--conditions C` is useful for a single-condition smoke test.
