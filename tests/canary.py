"""A canary for the test run: the router's real usage log and readiness record must not change while the tests run.

The real home folder comes from the password database, not from HOME, because the tests move HOME to a temporary
folder (see `tests/__init__.py`). A test that wrote to the real files would change their size, and the run then fails.
"""
from __future__ import annotations

import os
import pathlib
import pwd
import sys
from typing import Iterable, Mapping

REAL_HOME = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
REAL_STATE_FILES = tuple(REAL_HOME / ".local" / "state" / "model-router" / name for name in ("usage.jsonl", "readiness.json"))


def sizes(paths: Iterable[pathlib.Path]) -> dict[str, int | None]:
    """Each file's size in bytes, or None when it is not there."""
    return {str(path): (path.stat().st_size if path.exists() else None) for path in paths}


def changed(before: Mapping[str, int | None], after: Mapping[str, int | None]) -> list[str]:
    """The files whose size, or presence, differs between two readings."""
    return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))


def check_at_exit(before: Mapping[str, int | None], paths: Iterable[pathlib.Path]) -> None:
    """Fail the whole run, whatever unittest decided, if a watched file changed."""
    moved = changed(before, sizes(paths))
    if moved:
        print(f"\nCANARY: {len(moved)} real router state file(s) changed size during the tests: {', '.join(moved)}", file=sys.stderr)
        sys.stderr.flush()
        os._exit(1)
