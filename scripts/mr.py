#!/usr/bin/env python3
"""Run the router from a checkout: python3 -I -B scripts/mr.py review FILE. Isolated mode drops the working folder from the path, so add the repo."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from model_router.cli import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
