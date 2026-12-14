# Repository checks

Run from the repository root.

```sh
python -B lint/run_checks.py
python -B lint/run_checks.py --selftest-only
python -B lint/run_checks.py --strict
python -B -m unittest discover -s tests
```

The first command checks public skill names, inventory and resource closure, local links, recipe operations, routing fixtures, local path leaks, positive and negative linter fixtures, and bundled journal records. A failure is blocking. `--strict` lists advisory findings and dated journal leads. It does not certify current journal rules. `--selftest-only` skips the journal catalog scan.

Concept checks operate only on a caller-selected directory with `--concepts DIR`. The default command never scans a personal notes collection. A maintainer can supply additional machine-specific patterns with `LJ_HYGIENE_DENYLIST` pointing to a local file containing one regular expression per line.

[Behavioral tests](../tests/) exercise conflicts, source substitution, numerical direction, data conservation, labelled results, process boundaries, recipe replay and installation. [Evaluation](../evals/README.md) distinguishes deterministic tests from natural-language routing and scientific judgment. Use `python -B scripts/check_python_floor.py` under Python 3.11 for minimum-parser compatibility.

On POSIX use `make check` for lint plus tests. The [pre-commit hook](../hooks/pre-commit) is optional and runs only the repository checks. Installing it is a separate local configuration choice.
