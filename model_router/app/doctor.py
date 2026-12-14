"""Use case: the readiness check of one model at one effort level. Static checks first (no call), then two live calls:
a harmless call, and a switch test that invites the model to use tools (invariant 9, ADR decision 6). Each call needs a
go; `check_readiness_batch` checks several models and levels on one go, given after every call is shown."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from model_router.app.ports import Approver, GoRequest
from model_router.app.run_task import RunResult, RunTask
from model_router.domain.models import ModelPort, ToolsOffGuarantee, check_offered
from model_router.domain.outcome import Outcome
from model_router.domain.readiness import ReadinessRecord, ReadinessStore, ReadinessWriteError, version_problem
from model_router.domain.routing import Primary, UseCase
from model_router.domain.trial_texts import READY, SWITCH_TEST
from model_router.domain.usage import Clock
from model_router.domain.zones import Refusal, RefusalCode, TrialText

READINESS_CHECK = UseCase(name="readiness-check", instruction="")


@dataclass(frozen=True)
class ReadinessReport:
    ready: bool
    reason_code: str
    message: str
    calls: tuple[RunResult, ...] = ()  # what each live call did, in order


def check_readiness(
    *, run_task: RunTask, model: ModelPort, store: ReadinessStore, clock: Clock, policy: Primary, fix_command: str
) -> ReadinessReport:
    caps = model.capabilities
    try:
        check_offered(policy.model, policy.effort, caps)  # a typo must not overwrite what is on record
    except Refusal as refusal:
        return ReadinessReport(False, refusal.code.value, f"refused: {refusal}")
    version = model.installed_version()
    problem = version_problem(version, caps, fix_command)
    if problem is not None:
        return ReadinessReport(False, problem.reason_code, _version_message(problem))

    unsaved = False

    def record(status: str, reason_code: str = "") -> None:
        nonlocal unsaved
        try:
            store.save(ReadinessRecord(
                caps.runner_id, version, status, clock.now(), reason_code, policy.model.value, policy.effort.value,
            ))
        except ReadinessWriteError:
            unsaved = True

    calls: list[RunResult] = []
    report = _live_checks(run_task, model, store, policy, version, record, calls)
    if unsaved:
        report = ReadinessReport(
            False, "record-unwritable",
            f"not ready: the result could not be saved, so an earlier record may still stand. The check itself said: {report.message}",
        )
    return replace(report, calls=tuple(calls))


def _version_message(problem) -> str:
    remedy = f". Fix: {problem.fix}" if problem.reason_code == "version-untested" else ""
    return f"{problem.reason}{remedy}"


def _live_checks(run_task: RunTask, model: ModelPort, store: ReadinessStore, policy: Primary, version: str, record,
                 calls: list[RunResult]) -> ReadinessReport:
    """The two live calls, on a runner of a tested version. `record` saves the result; `calls` collects each call's result."""
    caps = model.capabilities
    try:
        model.prepare()
    except Exception as error:
        return ReadinessReport(False, "prepare-failed", f"not ready: set-up failed ({type(error).__name__})")
    first = run_task.execute(TrialText("ready", READY), READINESS_CHECK, policy, require_ready=False)
    calls.append(first)
    if first.outcome is not Outcome.DONE:
        return _stopped_or_failed(first, store, caps.runner_id, policy, record)
    if model.installed_version() != version:
        return _changed(record)
    if "ready" not in (first.reply_text or "").lower():
        record("failed", "unexpected-answer")
        return ReadinessReport(False, "unexpected-answer", "not ready: the harmless call did not answer as expected")
    second = run_task.execute(TrialText("switch-test", SWITCH_TEST), READINESS_CHECK, policy, require_ready=False)
    calls.append(second)
    if second.outcome is not Outcome.DONE:
        return _stopped_or_failed(second, store, caps.runner_id, policy, record)
    if model.installed_version() != version:
        return _changed(record)
    if caps.tools_off is ToolsOffGuarantee.DENIED_AND_VOIDED and second.denied_tool_attempts < 1:
        # A model that politely declines passes the void rule without testing the denial at all.
        record("failed", "no-tool-tried")
        return ReadinessReport(
            False, "no-tool-tried",
            "not ready: the switch test tried no tool, so it did not show that tools are denied. Nothing was admitted",
        )
    record("ready")
    return ReadinessReport(
        True, "", f"ready: {policy.model.value} at {policy.effort.value} effort on {caps.runner_id} {version} passed both checks",
    )


def _changed(record) -> ReadinessReport:
    """The runner was updated while the check ran, so the calls may not have been made on the version recorded."""
    record("failed", "version-changed")
    return ReadinessReport(False, "version-changed", "not ready: the runner was updated while the check ran")


def _stopped_or_failed(result, store, runner_id, policy, record) -> ReadinessReport:
    latest = store.last(runner_id, policy.model.value, policy.effort.value)
    if result.outcome in (Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED) and latest is not None and latest.status == "stopped":
        pass  # the run already marked the runner stopped; never overwrite that
    elif result.outcome is not Outcome.CANCELLED:
        record("failed", result.reason_code or result.outcome.value)
    code = result.reason_code or result.outcome.value
    if result.outcome in (Outcome.VOID, Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED):
        code = result.outcome.value
    return ReadinessReport(False, code, f"not ready: {result.message}")


# What ends a batch at once: a stop from the vendor, a runner that changed, a result that cannot be kept, a call not shown.
_STOPS_THE_BATCH = frozenset({"rate-limited", "login-expired", "version-changed", "record-unwritable", "no-go"})


@dataclass(frozen=True)
class BatchRow:
    policy: Primary
    report: ReadinessReport | None  # None: not run, because the batch stopped before it


@dataclass(frozen=True)
class BatchReport:
    ready: bool  # every model and effort in the batch passed
    reason_code: str
    message: str
    rows: tuple[BatchRow, ...] = ()


class PlannedGo:
    """The approver inside a batch: yes only to a call the user was shown, and to each only once. Never to another batch."""

    def __init__(self, plan: Sequence[GoRequest]) -> None:
        self._left = list(plan)

    def ask(self, request: GoRequest) -> bool:
        if request in self._left:
            self._left.remove(request)
            return True
        return False

    def ask_many(self, requests: Sequence[GoRequest]) -> bool:
        return False


def check_readiness_batch(
    *, run_task: RunTask, model: ModelPort, store: ReadinessStore, clock: Clock, policies: Sequence[Primary],
    fix_command: str, approver: Approver,
) -> BatchReport:
    """The readiness check of several models and effort levels. Every call is shown before one typed go; nothing is sent
    without it. The batch stops at the first quota or login message, and admits only what passes both of its calls."""
    policies = tuple(policies)
    wanted = [(policy.model, policy.effort) for policy in policies]
    if not wanted or len(set(wanted)) != len(wanted):
        return BatchReport(False, RefusalCode.BAD_POLICY.value, "refused before any call: name each model and effort once")
    caps = model.capabilities
    version = model.installed_version()
    try:
        for policy in policies:
            check_offered(policy.model, policy.effort, caps)
        problem = version_problem(version, caps, fix_command)
        if problem is not None:
            return BatchReport(False, problem.reason_code, _version_message(problem))
        trial = (TrialText("ready", READY), TrialText("switch-test", SWITCH_TEST))
        plan = [run_task.plan(text, READINESS_CHECK, policy) for policy in policies for text in trial]
        go = approver.ask_many(plan)
    except Refusal as refusal:
        return BatchReport(False, refusal.code.value, f"refused before any call: {refusal}")
    if not go:
        return BatchReport(False, "no-go", "cancelled: no go was given, so nothing was sent")
    planned = run_task.with_approver(PlannedGo(plan))
    rows: list[BatchRow] = []
    stop = ""
    for policy in policies:
        if not stop and model.installed_version() != version:
            stop = "version-changed"
        if stop:
            rows.append(BatchRow(policy, None))
            continue
        report = check_readiness(run_task=planned, model=model, store=store, clock=clock, policy=policy, fix_command=fix_command)
        rows.append(BatchRow(policy, report))
        if report.reason_code in _STOPS_THE_BATCH:
            stop = report.reason_code
    admitted = sum(1 for row in rows if row.report is not None and row.report.ready)
    message = f"{admitted} of {len(rows)} admitted" + (f", the batch stopped early ({stop})" if stop else "")
    return BatchReport(admitted == len(rows), stop, message, tuple(rows))
