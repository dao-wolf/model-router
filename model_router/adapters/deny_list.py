"""Adapter for the DenyListScreen port: the user's private deny-list, matched the way the privacy gate matches it, and
the gate's own secret checks (key and token shapes).

The rules live in one place, `scripts/privacy_gate.py`; this adapter loads that file rather than copy it. It says how
many matched, never what, and it reads the list afresh on each check.

Both the list and the text are folded the same way before matching (see `fold`), so an accented letter, a full-width
letter, an invisible mark or a no-break space cannot hide a term. Known limit: Cyrillic or Greek look-alike letters (for
example Cyrillic a (U+0430) for Latin a) are different letters, not variants of a Latin one, so they are NOT
caught. That limit holds for file text and purposes.
"""
from __future__ import annotations

import importlib.util
import sys
import unicodedata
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


def fold(text: str) -> str:
    """Make look-alike text comparable: NFKD-normalise, drop combining marks (Mn, Mc, Me) and format characters (Cf,
    such as U+200B, U+200D and U+00AD), casefold, and turn every space separator (Zs) into a plain space. Line breaks
    are kept as they are, because the list is read line by line and the gate treats them as separators.

    Known limit: Cyrillic or Greek look-alike letters (for example Cyrillic a (U+0430) for Latin a) are NOT
    caught, because they are different letters, not variants of a Latin one."""
    kept = []
    for char in unicodedata.normalize("NFKD", text):
        category = unicodedata.category(char)
        if category in ("Mn", "Mc", "Me", "Cf"):
            continue
        kept.append(" " if category == "Zs" else char)
    return "".join(kept).casefold()


class DenyListFile:
    """The user's private deny-list. Matching is the privacy gate's, on folded text. Cyrillic or Greek look-alike
    letters are NOT caught: a known limit for file text and purposes."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def hits(self, text: str) -> int:
        gate = _gate()
        try:
            terms = gate.parse_terms(fold(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            raise Refusal(RefusalCode.NO_DENY_LIST, "internal text and a purpose are checked against your private deny-list, and there is no deny-list at the path set") from None
        except (OSError, UnicodeError):
            raise Refusal(RefusalCode.NO_DENY_LIST, "your private deny-list cannot be read") from None
        if not terms:
            raise Refusal(RefusalCode.NO_DENY_LIST, "your private deny-list holds no terms, so it would check nothing")
        folded = fold(text)
        return sum(1 for term in terms if term.pattern.search(folded))

    def secrets(self, text: str) -> int:
        """Key and token shapes, counted as the gate reports them: once per line and kind. Emails and home paths,
        which the gate also flags, are not counted here."""
        gate = _gate()
        return sum(1 for line in text.split("\n") for label in gate.generic_labels(line) if label.startswith("secret:"))
