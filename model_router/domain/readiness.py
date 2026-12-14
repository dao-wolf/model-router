"""A model may run at an effort level only if its runner's last readiness check of that model at that level passed
for the version installed now (invariant 9). A quota or login message stops the whole runner until a check passes again."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Protocol

from model_router.domain.models import RunnerCapabilities


@dataclass(frozen=True)
class ReadinessRecord:
    """One readiness result. `status` is `ready` or `failed`, for the `model` and `effort` checked, or `stopped` (a quota
    or login message was seen), which names no model because it covers the whole runner."""

    runner_id: str
    version: str
    status: str
    checked_at: str
    reason_code: str = ""
    model: str = ""
    effort: str = ""


@dataclass(frozen=True)
class RunnerReadiness:
    """What is on record for one runner: a stop, if one stands, and the last result for each model and effort checked."""

    stop: ReadinessRecord | None = None
    checks: Mapping[tuple[str, str], ReadinessRecord] = field(default_factory=dict)

    def with_result(self, record: ReadinessRecord) -> "RunnerReadiness":
        """The state after one more result. Only a pass lifts a stop; a failed check never does."""
        if record.status == "stopped":
            return RunnerReadiness(stop=record, checks=self.checks)
        stop = None if record.status == "ready" else self.stop
        return RunnerReadiness(stop=stop, checks={**self.checks, (record.model, record.effort): record})

    def last(self, model: str, effort: str) -> ReadinessRecord | None:
        return self.stop or self.checks.get((model, effort))


@dataclass(frozen=True)
class NotReady:
    reason: str
    reason_code: str
    fix: str


class ReadinessWriteError(Exception):
    """The readiness record could not be saved."""


class ReadinessStore(Protocol):
    """Port: where readiness results are kept, outside the repo."""

    def last(self, runner_id: str, model: str, effort: str) -> ReadinessRecord | None:
        """What stands for this model and effort now: the runner's stop if there is one, else their last result."""
        ...

    def save(self, record: ReadinessRecord) -> None:
        """Keep the record, or raise ReadinessWriteError."""
        ...


def version_problem(installed_version: str | None, capabilities: RunnerCapabilities, fix: str) -> NotReady | None:
    """None if a readiness check can be run on the installed version; otherwise why not, and what to do about it."""
    if installed_version is None:
        return NotReady("not ready: the runner is not installed", "runner-missing", fix)
    if installed_version not in capabilities.tested_versions:
        # The readiness check refuses an untested version too, so its command alone would fix nothing.
        remedy = f"add it to the runner's tested versions in the code, after reading its release notes, then run: {fix}"
        return NotReady(f"not ready: version {installed_version} has not been tested", "version-untested", remedy)
    return None


def readiness_problem(
    record: ReadinessRecord | None, installed_version: str | None, capabilities: RunnerCapabilities, checked: str, fix: str
) -> NotReady | None:
    """None if the model may run; otherwise why not, and what fixes it. `checked` names what needs a check, for the message."""
    problem = version_problem(installed_version, capabilities, fix)
    if problem is not None:
        return problem
    if record is None:
        return NotReady(f"not ready: no readiness check on record for {checked}", "never-checked", fix)
    if record.status == "stopped":
        return NotReady(f"not ready: stopped after a {record.reason_code} message at {record.checked_at}", "stopped", fix)
    if record.status == "failed":
        return NotReady(f"not ready: the last readiness check failed ({record.reason_code})", "check-failed", fix)
    if record.status != "ready":
        return NotReady("not ready: the last readiness result is not understood", "record-invalid", fix)
    if record.version != installed_version:
        return NotReady("not ready: version changed since the last check", "version-changed", fix)
    return None
