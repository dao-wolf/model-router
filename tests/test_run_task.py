"""The review use case end to end with made-up collaborators: every refusal happens before any call."""
import json
import unittest
from dataclasses import replace

from model_router.app.ports import GoRequest
from model_router.app.run_task import FileRef, RunTask
from model_router.domain.models import AllowedModels
from model_router.domain.outcome import Outcome
from model_router.domain.readiness import ReadinessRecord
from model_router.domain.routing import CODE_REVIEW, Primary
from model_router.domain.usage import LogWriteError
from model_router.domain.zones import PastedText, Refusal, RefusalCode, TrialText, Zone
from model_router.adapters.zone_files import FileZoneSource
from model_router.domain.zones import ZoneMap
from tests.fakes import (
    FAKE_MODEL,
    FAKE_VERSION,
    FakeApprover,
    FakeClock,
    FakeHasher,
    FakeModel,
    MemoryLog,
    MemoryReadiness,
    StaticZoneSource,
    UnwritableReadiness,
    ready_record,
)
from tests.support import NotesTree, fixture_zone_map_dict, write

FIX = "model-router doctor"


def build(model=None, zone_source=None, approver=None, log=None, readiness=None, allowed=None, canary_text="a made-up diff"):
    model = model or FakeModel()
    parts = dict(
        zone_source=zone_source or StaticZoneSource(text=canary_text),
        model=model,
        allowed=allowed or AllowedModels(frozenset({FAKE_MODEL})),
        log=log or MemoryLog(),
        clock=FakeClock(),
        hasher=FakeHasher(),
        approver=approver or FakeApprover(),
        readiness=readiness if readiness is not None else MemoryReadiness(ready_record()),
        new_id=iter(f"run{i}" for i in range(1, 50)).__next__,
        fix_command=FIX,
    )
    return RunTask(**parts), parts


def review(task, path="notes/a.md"):
    return task.execute(FileRef(path), CODE_REVIEW, Primary(FAKE_MODEL))


class HappyPathTests(unittest.TestCase):
    def test_a_public_file_is_reviewed_and_logged(self):
        task, parts = build()
        result = review(task)
        self.assertIs(result.outcome, Outcome.DONE)
        self.assertEqual(result.reply_text, "1. line 3: a made-up defect")
        self.assertEqual(len(parts["model"].calls), 1)
        self.assertEqual([r.phase for r in parts["log"].records], ["intent", "outcome"])
        self.assertTrue(result.log_ok)

    def test_the_go_is_asked_once_with_what_the_user_needs_to_decide(self):
        task, parts = build(canary_text="x" * 42)
        review(task)
        (request,) = parts["approver"].requests
        self.assertIsInstance(request, GoRequest)
        self.assertEqual((request.vendor, request.plan, request.zone, request.text_chars, request.policy, request.model),
                         ("fake-vendor", "fake-plan", "public", 42, "primary", "fake-model-small"))

    def test_the_outcome_line_carries_the_token_counts(self):
        task, parts = build()
        review(task)
        outcome = parts["log"].records[-1]
        self.assertEqual(outcome.outcome, "done")
        self.assertEqual(outcome.usage.total_tokens, 15)
        self.assertEqual(outcome.model, "fake-model-small")

    def test_the_model_only_ever_sees_a_permitted_assignment(self):
        from model_router.domain.permit import PermittedAssignment
        task, parts = build()
        review(task)
        self.assertIsInstance(parts["model"].calls[0], PermittedAssignment)

    def test_the_log_never_holds_the_text_or_the_answer(self):
        task, parts = build(model=FakeModel(reply_text="ANSWER-CANARY-4411"), canary_text="TEXT-CANARY-9023 and more")
        result = review(task)
        joined = "\n".join(parts["log"].lines())
        self.assertNotIn("TEXT-CANARY-9023", joined)
        self.assertNotIn("ANSWER-CANARY-4411", joined)
        self.assertEqual(result.reply_text, "ANSWER-CANARY-4411")


class RefusalsBeforeAnyCallTests(unittest.TestCase):
    def assertNothingSent(self, parts):
        self.assertEqual(parts["model"].calls, [])
        self.assertEqual(parts["approver"].requests, [])
        self.assertNotIn("intent", [r.phase for r in parts["log"].records])

    def test_restricted_and_internal_text_is_refused_and_logged(self):
        for zone, code in ((Zone.RESTRICTED, "restricted-zone"), (Zone.INTERNAL, "internal-not-allowed")):
            task, parts = build(zone_source=StaticZoneSource(zone=zone))
            result = review(task)
            self.assertIs(result.outcome, Outcome.REFUSED)
            self.assertEqual(result.reason_code, code)
            self.assertNothingSent(parts)
            self.assertEqual([(r.phase, r.outcome, r.reason_code) for r in parts["log"].records], [("outcome", "refused", code)])

    def test_a_refusal_from_the_zone_source_ends_the_run(self):
        class Refusing:
            def read_zoned(self, path):
                raise Refusal(RefusalCode.UNMAPPED_FOLDER, "x")
        task, parts = build(zone_source=Refusing())
        result = review(task)
        self.assertIs(result.outcome, Outcome.REFUSED)
        self.assertEqual(result.reason_code, "unmapped-folder")
        self.assertNothingSent(parts)

    def test_pasted_text_is_refused(self):
        task, parts = build()
        result = task.execute(PastedText("some text"), CODE_REVIEW, Primary(FAKE_MODEL))
        self.assertEqual(result.reason_code, "no-zone")
        self.assertNothingSent(parts)

    def test_a_model_off_the_allowed_list_is_refused(self):
        task, parts = build(allowed=AllowedModels(frozenset()))
        result = review(task)
        self.assertEqual(result.reason_code, "model-not-allowed")
        self.assertNothingSent(parts)

    def test_a_text_too_long_for_the_runner_is_refused(self):
        task, parts = build(canary_text="x" * 10_001)
        self.assertEqual(review(task).reason_code, "too-long-for-runner")
        self.assertNothingSent(parts)

    def test_a_log_that_cannot_be_written_refuses_the_run_before_the_call(self):
        task, parts = build(log=MemoryLog(fail_on={"intent"}))
        result = review(task)
        self.assertIs(result.outcome, Outcome.REFUSED)
        self.assertEqual(result.reason_code, "log-unwritable")
        self.assertEqual(parts["model"].calls, [])

    def test_every_refusal_from_a_real_zone_map_stops_before_any_call(self):
        tree = NotesTree()
        self.addCleanup(tree.cleanup)
        root = tree.root
        write(root / "example-notes/private/a.md")
        write(root / "example-notes/team/a.md")
        write(root / "example-notes/archive/a.md")
        write(root / "example-notes/shared/example-needs-review.md")
        write(root / "example-notes/shared/fm.md", "---\nzone: restricted\n---\nx")
        write(root / "example-notes/other/a.md")
        write(tree.outside / "a.md")
        source = FileZoneSource(root, ZoneMap.from_dict(fixture_zone_map_dict()))
        cases = [
            root / "example-notes/private/a.md", root / "example-notes/team/a.md", root / "example-notes/archive/a.md",
            root / "example-notes/shared/example-needs-review.md", root / "example-notes/shared/fm.md",
            root / "example-notes/other/a.md", tree.outside / "a.md", root / "example-notes/shared/../private/a.md",
            root / "example-notes/shared/missing.md",
        ]
        for case in cases:
            task, parts = build(zone_source=source)
            result = task.execute(FileRef(str(case)), CODE_REVIEW, Primary(FAKE_MODEL))
            self.assertIs(result.outcome, Outcome.REFUSED, str(case))
            self.assertEqual(parts["model"].calls, [], str(case))
            self.assertEqual(parts["approver"].requests, [], str(case))

    def test_a_public_file_from_a_real_zone_map_goes(self):
        tree = NotesTree()
        self.addCleanup(tree.cleanup)
        write(tree.root / "example-notes/shared/a.md", "public words")
        source = FileZoneSource(tree.root, ZoneMap.from_dict(fixture_zone_map_dict()))
        task, parts = build(zone_source=source)
        result = task.execute(FileRef(str(tree.root / "example-notes/shared/a.md")), CODE_REVIEW, Primary(FAKE_MODEL))
        self.assertIs(result.outcome, Outcome.DONE)
        self.assertIn("public words", parts["model"].calls[0].prompt)


class ReadinessGateTests(unittest.TestCase):
    def test_a_runner_never_checked_is_not_ready(self):
        task, parts = build(readiness=MemoryReadiness(None))
        result = review(task)
        self.assertIs(result.outcome, Outcome.NOT_READY)
        self.assertEqual(result.reason_code, "never-checked")
        self.assertIn(FIX, result.message)
        self.assertEqual(parts["model"].calls, [])
        self.assertEqual(parts["approver"].requests, [])

    def test_a_changed_version_is_not_ready_and_says_so_plainly(self):
        task, parts = build(model=FakeModel(version="9.9.9"), readiness=MemoryReadiness(ready_record(version="9.9.8")))
        result = review(task)
        self.assertEqual(result.reason_code, "version-changed")
        self.assertIn("version changed", result.message)
        self.assertIn(FIX, result.message)

    def test_the_version_is_read_again_just_before_dispatch(self):
        task, parts = build()
        parts["model"].version = "0.0.1"  # changed after the check was saved
        result = review(task)
        self.assertEqual(result.reason_code, "version-untested")
        self.assertEqual(parts["model"].calls, [])

    def test_a_missing_runner_is_not_ready(self):
        task, parts = build(model=FakeModel(version=None))
        self.assertEqual(review(task).reason_code, "runner-missing")


class _UpdatesTheRunnerWhileAsking(FakeApprover):
    """An approver whose wait lets the runner update itself, as a CLI that updates on its own can."""

    def __init__(self, model, new_version, answer=True):
        super().__init__(answer=answer)
        self._model = model
        self._new_version = new_version

    def ask(self, request):
        self._model.version = self._new_version
        return super().ask(request)


class VersionChangesWhileTheGoWaitsTests(unittest.TestCase):
    """The version is read again after the go, because the go can wait for minutes (invariant 9)."""

    def _run(self, new_version, answer=True):
        model = FakeModel()
        approver = _UpdatesTheRunnerWhileAsking(model, new_version, answer=answer)
        task, parts = build(model=model, approver=approver)
        return review(task), parts

    def test_a_runner_that_updates_itself_while_the_go_waits_is_not_called(self):
        result, parts = self._run("8.8.8")
        self.assertIs(result.outcome, Outcome.NOT_READY)
        self.assertEqual(result.reason_code, "version-changed")
        self.assertEqual(parts["model"].calls, [])

    def test_the_run_says_what_happened_and_how_to_fix_it(self):
        result, _ = self._run("8.8.8")
        self.assertIn("updated while the go was being asked for", result.message)
        self.assertIn(FIX, result.message)

    def test_a_runner_that_goes_missing_while_the_go_waits_is_not_called(self):
        result, parts = self._run(None)
        self.assertEqual(result.reason_code, "version-changed")
        self.assertEqual(parts["model"].calls, [])

    def test_no_intent_line_is_written_for_a_call_that_was_not_made(self):
        _, parts = self._run("8.8.8")
        self.assertEqual([r.phase for r in parts["log"].records], ["outcome"])
        self.assertEqual(parts["log"].records[0].outcome, Outcome.NOT_READY.value)

    def test_a_tested_version_that_differs_from_the_checked_one_is_still_refused(self):
        model = FakeModel()
        model.capabilities = replace(model.capabilities, tested_versions=frozenset({FAKE_VERSION, "8.8.8"}))
        task, parts = build(model=model, approver=_UpdatesTheRunnerWhileAsking(model, "8.8.8"))
        result = review(task)
        self.assertEqual(result.reason_code, "version-changed")
        self.assertEqual(model.calls, [])

    def test_a_runner_that_does_not_change_is_called_as_before(self):
        result, parts = self._run(FAKE_VERSION)
        self.assertIs(result.outcome, Outcome.DONE)
        self.assertEqual(len(parts["model"].calls), 1)

    def test_a_trial_text_skips_this_check_with_the_rest_of_the_readiness_gate(self):
        model = FakeModel()
        task, parts = build(model=model, approver=_UpdatesTheRunnerWhileAsking(model, "8.8.8"))
        result = task.execute(TrialText("ready", "Reply with the single word ready."), CODE_REVIEW, Primary(FAKE_MODEL), require_ready=False)
        self.assertIs(result.outcome, Outcome.DONE)


class GoTests(unittest.TestCase):
    def test_a_go_that_is_not_given_cancels_the_run_before_any_call(self):
        task, parts = build(approver=FakeApprover(answer=False))
        result = review(task)
        self.assertIs(result.outcome, Outcome.CANCELLED)
        self.assertEqual(parts["model"].calls, [])
        self.assertEqual([r.phase for r in parts["log"].records], ["outcome"])

    def test_nobody_to_ask_refuses_the_run(self):
        task, parts = build(approver=FakeApprover(raises=Refusal(RefusalCode.NOT_ATTENDED, "no terminal")))
        result = review(task)
        self.assertIs(result.outcome, Outcome.REFUSED)
        self.assertEqual(result.reason_code, "not-attended")
        self.assertEqual(parts["model"].calls, [])

    def test_the_go_is_asked_after_the_zone_check_so_a_refused_text_is_never_offered(self):
        task, parts = build(zone_source=StaticZoneSource(zone=Zone.RESTRICTED))
        review(task)
        self.assertEqual(parts["approver"].requests, [])


class FailureTests(unittest.TestCase):
    def test_every_failure_from_the_runner_ends_the_run_with_that_outcome_and_no_retry(self):
        for failure in (Outcome.VOID, Outcome.TIMED_OUT, Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED):
            task, parts = build(model=FakeModel(failure=failure))
            result = review(task)
            self.assertIs(result.outcome, failure)
            self.assertIsNone(result.reply_text)
            self.assertEqual(len(parts["model"].calls), 1, "a failure stops and reports; no retry, no fallback")
            self.assertEqual([r.phase for r in parts["log"].records], ["intent", "outcome"])
            self.assertEqual(parts["log"].records[-1].outcome, failure.value)

    def test_a_quota_message_stops_every_later_run_until_the_check_is_redone(self):
        task, parts = build(model=FakeModel(failure=Outcome.RATE_LIMITED))
        review(task)
        self.assertEqual(parts["readiness"].record.status, "stopped")
        parts["model"].failure = None
        again = review(task)
        self.assertIs(again.outcome, Outcome.NOT_READY)
        self.assertEqual(again.reason_code, "stopped")
        self.assertEqual(len(parts["model"].calls), 1)

    def test_a_login_message_also_stops_later_runs(self):
        task, parts = build(model=FakeModel(failure=Outcome.LOGIN_EXPIRED))
        review(task)
        self.assertEqual(review(task).reason_code, "stopped")

    def test_a_timeout_or_void_does_not_stop_later_runs(self):
        task, parts = build(model=FakeModel(failure=Outcome.TIMED_OUT))
        review(task)
        self.assertEqual(parts["readiness"].record.status, "ready")

    def test_an_unexpected_error_in_an_adapter_is_a_void_run_and_its_message_is_not_logged(self):
        task, parts = build(model=FakeModel(raises=RuntimeError("TEXT-CANARY inside an error")))
        result = review(task)
        self.assertIs(result.outcome, Outcome.VOID)
        self.assertEqual(result.reason_code, "adapter-error")
        self.assertNotIn("CANARY", "\n".join(parts["log"].lines()))

    def test_a_reply_that_carries_another_zone_than_its_task_is_void(self):
        task, parts = build(model=FakeModel(zone=Zone.PUBLIC), zone_source=StaticZoneSource(zone=Zone.PUBLIC))
        parts["model"].zone = Zone.INTERNAL  # a reply must carry the zone of its task
        self.assertIs(review(task).outcome, Outcome.VOID)

    def test_an_outcome_line_that_cannot_be_written_is_reported_not_hidden(self):
        task, parts = build(log=MemoryLog(fail_on={"outcome"}))
        result = review(task)
        self.assertIs(result.outcome, Outcome.DONE)
        self.assertFalse(result.log_ok)

    def test_each_run_has_exactly_one_outcome_line(self):
        task, parts = build()
        review(task)
        review(task)
        outcomes = [r for r in parts["log"].records if r.phase == "outcome"]
        self.assertEqual(len(outcomes), 2)
        self.assertEqual(len({r.run_id for r in outcomes}), 2)


class AStopThatCannotBeSavedTests(unittest.TestCase):
    """A quota message must not cost the run its one outcome, whatever happens to the readiness record (invariant 12)."""

    def _run(self, failure):
        task, parts = build(model=FakeModel(failure=failure), readiness=UnwritableReadiness(ready_record()))
        return review(task), parts

    def test_the_run_still_ends_with_its_outcome_and_logs_it(self):
        for failure in (Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED):
            result, parts = self._run(failure)
            self.assertIs(result.outcome, failure)
            self.assertEqual([r.phase for r in parts["log"].records], ["intent", "outcome"])
            self.assertEqual(parts["log"].records[-1].outcome, failure.value)

    def test_the_user_is_told_that_later_runs_will_not_be_refused(self):
        result, _ = self._run(Outcome.RATE_LIMITED)
        self.assertIn("the stop could not be saved", result.message)
        self.assertIn("later runs will not be refused", result.message)

    def test_a_stop_that_is_saved_gives_no_warning(self):
        task, _ = build(model=FakeModel(failure=Outcome.RATE_LIMITED))
        self.assertNotIn("could not be saved", review(task).message)


class ZoneInTheLogOfARefusalTests(unittest.TestCase):
    """A refused text keeps its zone in the log, so the log says what was turned away."""

    def test_a_text_refused_for_its_zone_is_logged_with_that_zone(self):
        for zone in (Zone.INTERNAL, Zone.RESTRICTED):
            task, parts = build(zone_source=StaticZoneSource(zone=zone))
            self.assertIs(review(task).outcome, Outcome.REFUSED)
            self.assertEqual(parts["log"].records[-1].zone, zone.value)

    def test_a_text_with_no_zone_is_logged_as_none(self):
        task, parts = build()
        task.execute(PastedText("a made-up paste"), CODE_REVIEW, Primary(FAKE_MODEL))
        self.assertEqual(parts["log"].records[-1].zone, "none")

    def test_a_file_that_was_never_read_is_logged_as_none(self):
        class Refusing:
            def read_zoned(self, path):
                raise Refusal(RefusalCode.UNMAPPED_FOLDER, "made-up")

        task, parts = build(zone_source=Refusing())
        review(task)
        self.assertEqual(parts["log"].records[-1].zone, "none")


class TrialTextTests(unittest.TestCase):
    def test_a_trial_text_can_skip_the_readiness_gate_but_nothing_else_can(self):
        task, parts = build(readiness=MemoryReadiness(None))
        ok = task.execute(TrialText("ready", "Reply with the single word ready."), CODE_REVIEW, Primary(FAKE_MODEL), require_ready=False)
        self.assertIs(ok.outcome, Outcome.DONE)
        with self.assertRaises(ValueError):
            task.execute(FileRef("a.md"), CODE_REVIEW, Primary(FAKE_MODEL), require_ready=False)

    def test_a_trial_text_still_needs_the_go(self):
        task, parts = build(approver=FakeApprover(answer=False))
        result = task.execute(TrialText("ready", "Reply with the single word ready."), CODE_REVIEW, Primary(FAKE_MODEL), require_ready=False)
        self.assertIs(result.outcome, Outcome.CANCELLED)


if __name__ == "__main__":
    unittest.main()
