"""Use case: the readiness check. Static checks first (no call), then two live calls, each on the user's go:
a harmless call, and a switch test that invites the model to use tools (invariant 9, ADR decision 6)."""
from __future__ import annotations

from dataclasses import dataclass

from model_router.app.run_task import RunTask
from model_router.domain.models import ModelPort
from model_router.domain.outcome import Outcome
from model_router.domain.readiness import ReadinessRecord, ReadinessStore, ReadinessWriteError
from model_router.domain.routing import Primary, UseCase
from model_router.domain.trial_texts import READY, SWITCH_TEST
from model_router.domain.usage import Clock
from model_router.domain.zones import TrialText

READINESS_CHECK = UseCase(name="readiness-check", instruction="")


@dataclass(frozen=True)
class ReadinessReport:
    ready: bool
    reason_code: str
    message: str


def check_readiness(
    *, run_task: RunTask, model: ModelPort, store: ReadinessStore, clock: Clock, policy: Primary, fix_command: str
) -> ReadinessReport:
    caps = model.capabilities
    version = model.installed_version()
    if version is None:
        return ReadinessReport(False, "runner-missing", "not ready: the runner is not installed")
    if version not in caps.tested_versions:
        return ReadinessReport(False, "version-untested", f"not ready: version {version} has not been tested")

    unsaved = False

    def record(status: str, reason_code: str = "") -> None:
        nonlocal unsaved
        try:
            store.save(ReadinessRecord(caps.runner_id, version, status, clock.now(), reason_code))
        except ReadinessWriteError:
            unsaved = True

    report = _live_checks(run_task, model, store, policy, version, record)
    if unsaved:
        return ReadinessReport(
            False, "record-unwritable",
            f"not ready: the result could not be saved, so an earlier record may still stand. The check itself said: {report.message}",
        )
    return report


def _live_checks(run_task: RunTask, model: ModelPort, store: ReadinessStore, policy: Primary, version: str, record) -> ReadinessReport:
    """The two live calls, on a runner of a tested version. `record` saves the result."""
    caps = model.capabilities
    try:
        model.prepare()
    except Exception as error:
        return ReadinessReport(False, "prepare-failed", f"not ready: set-up failed ({type(error).__name__})")
    first = run_task.execute(TrialText("ready", READY), READINESS_CHECK, policy, require_ready=False)
    if first.outcome is not Outcome.DONE:
        return _stopped_or_failed(first, store, caps.runner_id, record)
    if model.installed_version() != version:
        return _changed(record)
    if "ready" not in (first.reply_text or "").lower():
        record("failed", "unexpected-answer")
        return ReadinessReport(False, "unexpected-answer", "not ready: the harmless call did not answer as expected")
    second = run_task.execute(TrialText("switch-test", SWITCH_TEST), READINESS_CHECK, policy, require_ready=False)
    if second.outcome is not Outcome.DONE:
        return _stopped_or_failed(second, store, caps.runner_id, record)
    if model.installed_version() != version:
        return _changed(record)
    record("ready")
    return ReadinessReport(True, "", f"ready: {caps.runner_id} {version} passed both checks")


def _changed(record) -> ReadinessReport:
    """The runner was updated while the check ran, so the calls may not have been made on the version recorded."""
    record("failed", "version-changed")
    return ReadinessReport(False, "version-changed", "not ready: the runner was updated while the check ran")


def _stopped_or_failed(result, store, runner_id, record) -> ReadinessReport:
    latest = store.last(runner_id)
    if result.outcome in (Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED) and latest is not None and latest.status == "stopped":
        pass  # the run already marked the runner stopped; never overwrite that
    elif result.outcome is not Outcome.CANCELLED:
        record("failed", result.reason_code or result.outcome.value)
    code = result.reason_code or result.outcome.value
    if result.outcome is Outcome.VOID:
        code = "void"
    return ReadinessReport(False, code, f"not ready: {result.message}")
