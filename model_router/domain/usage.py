"""Usage context: what each call cost, and what the user said it was for. A record never holds the text sent or received."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Protocol

from model_router.domain.models import Usage

# Short, plain codes only: no spaces, so a sentence of document text cannot fit in any field.
_PLAIN = re.compile(r"[A-Za-z0-9._:+-]{0,80}")
_PHASES = ("intent", "outcome")
MAX_PURPOSE_CHARS = 80
# Control and format characters, and line or paragraph breaks: none may be in a purpose.
_NOT_IN_A_LINE = frozenset({"Cc", "Cf", "Co", "Cs", "Zl", "Zp"})


@dataclass(frozen=True)
class Purpose:
    """A short label the user gives a run: what it is for. One line of at most 80 characters, with no control
    characters. It is kept only in the local usage log and is never sent to a model. Before a run uses it, it passes
    the same screens as internal text (key or token shapes, then the private deny-list). An error never repeats it."""

    text: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise ValueError("a purpose is text")
        if len(self.text) > MAX_PURPOSE_CHARS:
            raise ValueError(f"a purpose is at most {MAX_PURPOSE_CHARS} characters, and this one has {len(self.text)}")
        if self.text != self.text.strip() or any(unicodedata.category(ch) in _NOT_IN_A_LINE for ch in self.text):
            raise ValueError("a purpose is one line of plain text, with no control characters and no spaces around it")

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
