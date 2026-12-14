"""Adapter for the DenyListScreen port: the user's private deny-list, matched the way the privacy gate matches it, and
the gate's own secret checks (key and token shapes).

The rules live in one place, `scripts/privacy_gate.py`; this adapter loads that file rather than copy it. It says how
many matched, never what, and it reads the list afresh on each check.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Mapping

from model_router.adapters.private_files import REPO_ROOT
from model_router.domain.zones import Refusal, RefusalCode

_GATE_FILE = REPO_ROOT / "scripts" / "privacy_gate.py"
_GATE_NAME = "model_router_privacy_gate"


def _gate() -> ModuleType:
    """The privacy gate, loaded once from this checkout."""
    if _GATE_NAME in sys.modules:
        return sys.modules[_GATE_NAME]
    spec = importlib.util.spec_from_file_location(_GATE_NAME, _GATE_FILE)
    if spec is None or spec.loader is None:
        raise Refusal(RefusalCode.NO_DENY_LIST, "the privacy gate's matching cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_GATE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        del sys.modules[_GATE_NAME]
        raise Refusal(RefusalCode.NO_DENY_LIST, "the privacy gate's matching cannot be loaded") from None
    return module


def default_denylist(environ: Mapping[str, str]) -> Path:
    """Where the privacy gate looks for the deny-list: its environment variable, then its default under the home folder."""
    gate = _gate()
    chosen = environ.get(gate.ENV_DENYLIST, "").strip() or gate.DEFAULT_DENYLIST
    if chosen.startswith("~/"):
        return Path(environ.get("HOME") or Path.home()) / chosen[2:]
    return Path(chosen)


class DenyListFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def hits(self, text: str) -> int:
        gate = _gate()
        try:
            terms = gate.load_denylist(self._path)
        except FileNotFoundError:
            raise Refusal(RefusalCode.NO_DENY_LIST, "internal text and a purpose are checked against your private deny-list, and there is no deny-list at the path set") from None
        except (OSError, UnicodeError):
            raise Refusal(RefusalCode.NO_DENY_LIST, "your private deny-list cannot be read") from None
        if not terms:
            raise Refusal(RefusalCode.NO_DENY_LIST, "your private deny-list holds no terms, so it would check nothing")
        return sum(1 for term in terms if term.pattern.search(text))

    def secrets(self, text: str) -> int:
        """Key and token shapes, counted as the gate reports them: once per line and kind. Emails and home paths,
        which the gate also flags, are not counted here."""
        gate = _gate()
        return sum(1 for line in text.split("\n") for label in gate.generic_labels(line) if label.startswith("secret:"))
