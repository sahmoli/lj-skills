PYTHON ?= python3
export MPLCONFIGDIR ?= $(CURDIR)/.mplconfig
.PHONY: check audit test selftest hook

check:
	@$(PYTHON) -B lint/run_checks.py
	@$(PYTHON) -B -m unittest discover -s tests

audit:
	@$(PYTHON) -B lint/run_checks.py --strict

selftest:
	@$(PYTHON) -B lint/run_checks.py --selftest-only

test:
	@$(PYTHON) -B -m unittest discover -s tests -v

hook:
	@ln -s "$(CURDIR)/hooks/pre-commit" "$$(git rev-parse --git-path hooks)/pre-commit"
