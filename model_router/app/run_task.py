"""Use case: send one task to one model, refusing before any call and logging each call.

Order: screen the purpose, if one was given -> read and zone-check (internal text also against the deny-list) -> allowed models
and capabilities -> readiness -> the user's go -> intent line -> the call -> outcome line. The call is made once, with the
model and effort of the policy given: a failure ends the run, and nothing here picks another model or effort. Nothing
here names a vendor, harness or model.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass

from model_router.app.ports import Approver, GoRequest, IdSource
from model_router.domain.models import AllowedModels, ModelFailure, ModelPort, ModelReply, Usage, check_dispatch
from model_router.domain.outcome import Outcome
from model_router.domain.permit import PermittedAssignment, permit, screen_text
from model_router.domain.readiness import ReadinessRecord, ReadinessStore, ReadinessWriteError, readiness_problem, version_problem
from model_router.domain.routing import Primary, Run, Task, UseCase
from model_router.domain.usage import CallRecord, Clock, Hasher, LogWriteError, Purpose, UsageLog
from model_router.domain.zones import (
    ChangeSource,
    DenyListScreen,
    PastedText,
    Refusal,
    RefusalCode,
    TrialText,
    ZonedText,
    ZoneSource,
)

_STOPS_LATER_RUNS = {Outcome.RATE_LIMITED: "rate-limited", Outcome.LOGIN_EXPIRED: "login-expired"}


@dataclass(frozen=True)
class FileRef:
    """A file to read through the zone source."""

    path: str


@dataclass(frozen=True)
class RepoRef:
    """A repository's change, read where it is through the change source: the branch since main, or what is staged."""

    path: str
    staged: bool = False

    @property
    def described(self) -> str:
        return "staged change" if self.staged else "branch change since main"


@dataclass(frozen=True)
class RunResult:
    run_id: str
    outcome: Outcome
    reason_code: str
    message: str
    reply_text: str | None
    log_ok: bool
    tokens: int | None = None
    denied_tool_attempts: int = 0


class RunTask:
    def __init__(
        self,
        *,
        zone_source: ZoneSource,
        model: ModelPort,
        allowed: AllowedModels,
        log: UsageLog,
        clock: Clock,
        hasher: Hasher,
        approver: Approver,
        readiness: ReadinessStore,
        new_id: IdSource,
        fix_command: str,
        screen: DenyListScreen | None = None,
        changes: ChangeSource | None = None,
    ) -> None:
        self._zones = zone_source
        self._model = model
        self._allowed = allowed
        self._log = log
        self._clock = clock
        self._hasher = hasher
        self._approver = approver
        self._readiness = readiness
        self._new_id = new_id
        self._fix = fix_command
        self._screen = screen  # internal text is refused without one
        self._changes = changes  # a repository's change is refused without one

    def with_approver(self, approver: Approver) -> "RunTask":
        """The same use case, asking a different approver."""
        clone = copy.copy(self)
        clone._approver = approver
        return clone

    def plan(self, source: TrialText, use_case: UseCase, policy: Primary) -> GoRequest:
        """What the go for a call of one of the router's own trial texts will show, after the checks `execute` makes
        before its go. Sends nothing and writes nothing; raises Refusal where `execute` would refuse."""
        if not isinstance(source, TrialText):
            raise ValueError("only the router's own trial texts can be planned before their call")
        (assignment,) = policy.assign(Task(use_case=use_case, source=source))
        permitted = permit(assignment, self._model.destination, self._screen)
        check_dispatch(permitted.model, permitted.effort, len(permitted.prompt), self._allowed, self._model.capabilities)
        return self._go_request(permitted, policy)

    def execute(
        self,
        source: FileRef | RepoRef | TrialText | PastedText | ZonedText,
        use_case: UseCase,
        policy: Primary,
        *,
        require_ready: bool = True,
        purpose: Purpose = Purpose(),
    ) -> RunResult:
        if not require_ready and not isinstance(source, TrialText):
            raise ValueError("the readiness gate may be skipped only for the router's own trial texts")
        run = Run(run_id=self._new_id(), task=None)  # type: ignore[arg-type]
        self._log_ok = True
        caps = self._model.capabilities
        permitted: PermittedAssignment | None = None
        described = "file"
        try:
            if purpose.text:
                screen_text(purpose.text, self._screen, "purpose")  # before anything is read, asked or logged
            run.purpose = purpose.text
            if isinstance(source, FileRef):
                source = self._zones.read_zoned(source.path)
            elif isinstance(source, RepoRef):
                if self._changes is None:
                    raise Refusal(RefusalCode.UNKNOWN_SOURCE, "no change source is set up")
                described = source.described
                source = self._changes.read_change(source.path, source.staged)
            run.task = Task(use_case=use_case, source=source)
            (assignment,) = policy.assign(run.task)
            permitted = permit(assignment, self._model.destination, self._screen)
            check_dispatch(permitted.model, permitted.effort, len(permitted.prompt), self._allowed, caps)
        except Refusal as refusal:
            return self._finish(run, permitted, policy, Outcome.REFUSED, refusal.code.value, f"refused: {refusal}")
        version_checked: str | None = None
        if require_ready:
            version_checked = self._model.installed_version()
            record = self._readiness.last(caps.runner_id, permitted.model.value, permitted.effort.value)
            checked = f"{permitted.model.value} at {permitted.effort.value} effort"
            problem = readiness_problem(record, version_checked, caps, checked, self._fix)
            if problem is not None:
                return self._finish(run, permitted, policy, Outcome.NOT_READY, problem.reason_code, f"{problem.reason}. Fix: {problem.fix}")
        try:
            go = self._approver.ask(self._go_request(permitted, policy, run.purpose, described))
        except Refusal as refusal:
            return self._finish(run, permitted, policy, Outcome.REFUSED, refusal.code.value, f"refused: {refusal}")
        if not go:
            return self._finish(run, permitted, policy, Outcome.CANCELLED, "no-go", "cancelled: no go was given")
        version_now = self._model.installed_version() if require_ready else None
        if version_now != version_checked:
            # The go can wait for minutes, and a CLI can update itself meanwhile: what was checked is no longer what would run.
            untested = version_problem(version_now, caps, self._fix)
            return self._finish(
                run, permitted, policy, Outcome.NOT_READY, "version-changed",
                f"not ready: the runner was updated while the go was being asked for. Fix: {untested.fix if untested else self._fix}",
            )
        try:
            self._log.append(self._record("intent", run, permitted, policy))
        except LogWriteError:
            return self._finish(run, permitted, policy, Outcome.REFUSED, RefusalCode.LOG_UNWRITABLE.value, "refused: the usage log cannot be written")
        try:
            reply = self._model.run(permitted)
            if not isinstance(reply, ModelReply) or reply.zone is not permitted.zone:
                return self._finish(run, permitted, policy, Outcome.VOID, "reply-invalid", "void: the reply did not carry its task's zone")
        except ModelFailure as failure:
            warning = self._stop_if_needed(failure.outcome, caps.runner_id)
            message = f"{self._failure_message(failure, permitted)}{warning}"
            return self._finish(run, permitted, policy, failure.outcome, failure.reason_code, message)
        except Exception as error:  # an adapter bug is a void run, and its message (which could hold text) is dropped
            return self._finish(run, permitted, policy, Outcome.VOID, "adapter-error", f"void: the adapter failed ({type(error).__name__})")
        return self._finish(run, permitted, policy, Outcome.DONE, "", "done", reply=reply)

    def _failure_message(self, failure: ModelFailure, permitted: PermittedAssignment) -> str:
        """One plain line. A quota or login message says that nothing else was tried, and what to do."""
        asked = f"{permitted.model.value} at {permitted.effort.value} effort"
        if failure.outcome is Outcome.RATE_LIMITED:
            return (f"rate-limited: the plan's quota or rate limit stopped {asked}. No other model or effort was tried. "
                    f"When the allowance resets, run: {self._fix}")
        if failure.outcome is Outcome.LOGIN_EXPIRED:
            return (f"login-expired: the runner's sign-in was refused or has expired, for {asked}. No other model or effort "
                    f"was tried. Sign in again, then run: {self._fix}")
        return f"{failure.outcome.value}: {failure.reason_code or 'no reason given'}"

    def _go_request(self, permitted: PermittedAssignment, policy: Primary, purpose: str = "", described: str = "file") -> GoRequest:
        destination = permitted.destination
        task = permitted.assignment.task
        return GoRequest(
            vendor=destination.vendor, plan=destination.plan, data_use=destination.data_use.value,
            runner_id=self._model.capabilities.runner_id, model=permitted.model.value, effort=permitted.effort.value,
            zone=permitted.zone.value,
            text_chars=len(task.source.text), policy=policy.name, use_case=task.use_case.name,
            source=f"trial text {task.source.name}" if isinstance(task.source, TrialText) else described,
            purpose=purpose,
        )

    def _stop_if_needed(self, outcome: Outcome, runner_id: str) -> str:
        """Mark the runner stopped. Returns a warning for the user if that could not be saved, else nothing:
        the run has already made its call, so it must still end in its outcome."""
        reason = _STOPS_LATER_RUNS.get(outcome)
        if reason is None:
            return ""
        version = self._model.installed_version() or "unknown"
        try:
            self._readiness.save(ReadinessRecord(runner_id, version, "stopped", self._clock.now(), reason))
        except ReadinessWriteError:
            return ". Warning: the stop could not be saved, so later runs will not be refused. Send nothing more until the readiness record can be written"
        return ""

    def _record(self, phase: str, run: Run, permitted: PermittedAssignment | None, policy: Primary, reply: ModelReply | None = None) -> CallRecord:
        task = run.task
        text = task.source.text if task is not None and hasattr(task.source, "text") else ""
        if permitted is not None:
            zone = permitted.zone.value
        elif task is not None and isinstance(task.source, ZonedText):
            zone = task.source.zone.value  # refused before any permit: still say what was turned away
        else:
            zone = "none"
        return CallRecord(
            phase=phase,
            run_id=run.run_id,
            at=self._clock.now(),
            use_case=task.use_case.name if task else "none",
            policy=policy.name,
            runner=self._model.capabilities.runner_id,
            model=permitted.model.value if permitted else policy.model.value,
            effort=permitted.effort.value if permitted else policy.effort.value,
            zone=zone,
            tools_off_proof=reply.tools_off_proof if reply else "pending",
            usage=reply.usage if reply else Usage.unknown(),
            text_chars=len(text),
            text_hash=self._hasher.keyed_hash(text) if text else "",
            outcome=run.outcome.value if run.outcome else "",
            reason_code=run.reason_code,
            denied_tool_attempts=reply.denied_tool_attempts if reply else 0,
            purpose=run.purpose,
        )

    def _finish(
        self, run: Run, permitted: PermittedAssignment | None, policy: Primary, outcome: Outcome, reason_code: str,
        message: str, reply: ModelReply | None = None,
    ) -> RunResult:
        run.end(outcome, reason_code)
        try:
            self._log.append(self._record("outcome", run, permitted, policy, reply))
        except LogWriteError:
            self._log_ok = False
        return RunResult(
            run_id=run.run_id, outcome=outcome, reason_code=reason_code, message=message,
            reply_text=reply.text if reply else None, log_ok=self._log_ok,
            tokens=reply.usage.total_tokens if reply else None,
            denied_tool_attempts=reply.denied_tool_attempts if reply else 0,
        )
