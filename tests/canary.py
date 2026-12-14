"""A canary for the test run: the router's real usage log, readiness record, zone map and internal-text setting must not
change while the tests run.

The real home folder comes from the password database, not from HOME, because the tests move HOME to a temporary
folder (see `tests/__init__.py`). A test that wrote to the real files would change their size or modification time, and the run then fails.
"""
from __future__ import annotations

import os
import pathlib
import pwd
import sys
from typing import Iterable, Mapping

REAL_HOME = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
REAL_STATE_FILES = (
    *(REAL_HOME / ".local" / "state" / "model-router" / name for name in ("usage.jsonl", "readiness.json")),
    *(REAL_HOME / ".config" / "model-router" / name for name in ("zone-map.json", "internal-text.json")),
)


Reading = tuple[int, int] | None  # (size in bytes, modification time in nanoseconds), or None when the file is not there


def readings(paths: Iterable[pathlib.Path]) -> dict[str, Reading]:
    """Each file's size and modification time (nanoseconds), or None when it is not there."""
    result: dict[str, Reading] = {}
    for path in paths:
        try:
            stat = path.stat()
        except FileNotFoundError:
            result[str(path)] = None
        else:
            result[str(path)] = (stat.st_size, stat.st_mtime_ns)
    return result


sizes = readings  # the name tests/__init__.py still uses


def changed(before: Mapping[str, Reading], after: Mapping[str, Reading]) -> list[str]:
    """The files whose size, modification time or presence differs between two readings."""
    return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))


def alarm_message(moved: list[str]) -> str:
    """What the alarm says. A real router run by the user can also write the real log while the tests run."""
    return (
        f"CANARY: {len(moved)} real router state file(s) changed during the tests (size or modification time): {', '.join(moved)}. "
        "If you ran the router meanwhile, re-run the tests. "
        "Otherwise a test reached the real files: find it before trusting this run."
    )


def check_at_exit(before: Mapping[str, Reading], paths: Iterable[pathlib.Path]) -> None:
    """Fail the whole run, whatever unittest decided, if a watched file changed."""
    moved = changed(before, readings(paths))
    if moved:
        print("\n" + alarm_message(moved), file=sys.stderr)
        sys.stderr.flush()
        os._exit(1)
