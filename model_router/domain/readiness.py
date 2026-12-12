"""A runner may run only if its last readiness check passed for the version installed now (invariant 9)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from model_router.domain.models import RunnerCapabilities


@dataclass(frozen=True)
class ReadinessRecord:
    """The last readiness result for one runner. `status` is `ready` or `stopped` (a quota or login message was seen)."""

    runner_id: str
    version: str
    status: str
    checked_at: str
    reason_code: str = ""


@dataclass(frozen=True)
class NotReady:
    reason: str
    reason_code: str
    fix: str


class ReadinessWriteError(Exception):
    """The readiness record could not be saved."""


class ReadinessStore(Protocol):
    """Port: where the last readiness result is kept, outside the repo."""

    def last(self, runner_id: str) -> ReadinessRecord | None: ...

    def save(self, record: ReadinessRecord) -> None:
        """Keep the record, or raise ReadinessWriteError."""
        ...


def readiness_problem(
    record: ReadinessRecord | None, installed_version: str | None, capabilities: RunnerCapabilities, fix: str
) -> NotReady | None:
    """None if the runner may run; otherwise why not, and the one command that fixes it."""
    if installed_version is None:
        return NotReady("not ready: the runner is not installed", "runner-missing", fix)
    if installed_version not in capabilities.tested_versions:
        return NotReady(f"not ready: version {installed_version} has not been tested", "version-untested", fix)
    if record is None:
        return NotReady("not ready: no readiness check on record", "never-checked", fix)
    if record.status == "stopped":
        return NotReady(f"not ready: stopped after a {record.reason_code} message at {record.checked_at}", "stopped", fix)
    if record.status == "failed":
        return NotReady(f"not ready: the last readiness check failed ({record.reason_code})", "check-failed", fix)
    if record.status != "ready":
        return NotReady("not ready: the last readiness result is not understood", "record-invalid", fix)
    if record.version != installed_version:
        return NotReady("not ready: version changed since the last check", "version-changed", fix)
    return None
