#!/usr/bin/env python3
"""Thin compatibility entrypoint delegating whole-book companion checks to `validate_companion.py`."""
from __future__ import annotations

import sys
from validate_companion import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
