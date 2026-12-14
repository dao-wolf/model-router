"""Test package set-up, run once before any test: HOME moves to a temporary folder, so nothing can reach the real one by
accident; the router's own settings (MR_ variables) are dropped from the environment; and the canary fails the run if the router's real usage log, readiness record, zone map or internal-text setting
changed size or modification time."""
import atexit
import os
import shutil
import tempfile

from tests import canary

_BEFORE = canary.sizes(canary.REAL_STATE_FILES)
_HOME = tempfile.mkdtemp(prefix="mr-test-home-")
os.environ["HOME"] = _HOME
for _name in [name for name in os.environ if name.startswith("MR_")]:
    del os.environ[_name]  # the router's settings from the caller's environment would point a test at real files


def _at_exit():
    shutil.rmtree(_HOME, ignore_errors=True)
    canary.check_at_exit(_BEFORE, canary.REAL_STATE_FILES)


atexit.register(_at_exit)
