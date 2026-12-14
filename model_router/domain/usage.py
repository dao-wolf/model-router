"""Usage context: what each call cost, and what the user said it was for. A record never holds the text sent or received."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

from model_router.domain.models import Usage

# Short, plain codes only: no spaces, so a sentence of document text cannot fit in any field.
_PLAIN = re.compile(r"[A-Za-z0-9._:+-]{0,80}")
_PHASES = ("intent", "outcome")
MAX_PURPOSE_CHARS = 80
# Printable ASCII only: letters, digits, spaces and punctuation. One rule shuts out look-alike letters (which a
# deny-list cannot match), invisible and private-use characters, line breaks, and code points that make a short
# label long.
_PRINTABLE_ASCII = frozenset(chr(code) for code in range(0x20, 0x7F))


@dataclass(frozen=True)
class Purpose:
    """A short label the user gives a run: what it is for. At most 80 characters of printable ASCII, with no spaces
    around it. It is kept only in the local usage log and is never sent to a model. Before a run uses it, it passes
    the same screens as internal text (key or token shapes, then the private deny-list). An error never repeats it:
    it gives counts only."""

    text: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise ValueError("a purpose is text")
        if len(self.text) > MAX_PURPOSE_CHARS:
            raise ValueError(f"a purpose is at most {MAX_PURPOSE_CHARS} characters, and this one has {len(self.text)}")
        others = sum(1 for ch in self.text if ch not in _PRINTABLE_ASCII)
        if others:
            raise ValueError(f"a purpose is printable ASCII only (letters, digits, spaces and punctuation), and this one "
                             f"has {others} other characters")
        if self.text != self.text.strip():
            raise ValueError("a purpose has no spaces before or after it")

    @classmethod
    def given(cls, typed: str) -> "Purpose":
        """A purpose from what the user typed, with the spaces around it trimmed."""
        return cls(typed.strip())


def _plain(name: str, value: object, required: bool = False) -> str:
    if not isinstance(value, str) or not _PLAIN.fullmatch(value) or (required and not value):
        raise ValueError(f"{name} must be a short plain code")
    return value


def _whole(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a whole number of zero or more")
    return value


@dataclass(frozen=True)
class CallRecord:
    """One line of the usage log: an intent before a call, an outcome after it."""

    phase: str
    run_id: str
    at: str
    use_case: str
    policy: str
    runner: str
    model: str
    effort: str
    zone: str
    tools_off_proof: str
    usage: Usage
    text_chars: int
    text_hash: str
    outcome: str
    reason_code: str
    denied_tool_attempts: int
    purpose: str = ""  # the user's label for the run, once screened (see Purpose)

    def __post_init__(self) -> None:
        if self.phase not in _PHASES:
            raise ValueError("phase is intent or outcome")
        for name in ("run_id", "at", "use_case", "policy", "runner", "model", "effort", "zone", "tools_off_proof"):
            _plain(name, getattr(self, name), required=True)
        for name in ("text_hash", "outcome", "reason_code"):
            _plain(name, getattr(self, name))
        _whole("text_chars", self.text_chars)
        _whole("denied_tool_attempts", self.denied_tool_attempts)
        Purpose(self.purpose)  # one rule for a purpose, wherever it is made

    def to_json_line(self) -> str:
        return json.dumps(
            {
                "phase": self.phase, "run_id": self.run_id, "at": self.at, "use_case": self.use_case,
                "policy": self.policy, "runner": self.runner, "model": self.model, "effort": self.effort, "zone": self.zone,
                "tools_off_proof": self.tools_off_proof, "usage": self.usage.as_record(),
                "text_chars": self.text_chars, "text_hash": self.text_hash, "outcome": self.outcome,
                "reason_code": self.reason_code, "denied_tool_attempts": self.denied_tool_attempts, "purpose": self.purpose,
            },
            sort_keys=True,
            separators=(",", ":"),
        )


class LogWriteError(Exception):
    """The usage log could not be written."""


class UsageLog(Protocol):
    """Port: an append-only log. Append must not return until the line is written, or raise LogWriteError."""

    def append(self, record: CallRecord) -> None: ...


class Clock(Protocol):
    def now(self) -> str:
        """The time as `YYYY-MM-DDTHH:MM:SSZ`, UTC."""
        ...


class Hasher(Protocol):
    def keyed_hash(self, text: str) -> str:
        """A keyed hash (the key lives outside any repo), so short text cannot be guessed from the log."""
        ...
