"""The readiness check: static checks first, then two live trial calls (a harmless one and a tools-off switch test)."""
import unittest

from model_router.app.doctor import check_readiness
from model_router.app.run_task import RunTask
from model_router.domain.models import AllowedModels
from model_router.domain.outcome import Outcome
from model_router.domain.readiness import readiness_problem
from model_router.domain.routing import Primary
from tests.fakes import (
    FAKE_MODEL, FakeApprover, FakeClock, FakeHasher, FakeModel, MemoryLog, MemoryReadiness, StaticZoneSource,
    UnwritableReadiness,
)

FIX = "model-router doctor"


class SequencedModel(FakeModel):
    """A fake that answers each call from a list."""

    def __init__(self, answers, **kwargs):
        super().__init__(**kwargs)
        self.answers = list(answers)

    def run(self, permitted):
        self.reply_text = self.answers[min(len(self.calls), len(self.answers) - 1)]
        failure = self.failure
        if isinstance(failure, list):
            self.failure = failure[min(len(self.calls), len(failure) - 1)]
        try:
            return super().run(permitted)
        finally:
            self.failure = failure


def build(model, approver=None, readiness=None):
    store = readiness if readiness is not None else MemoryReadiness(None)
    log = MemoryLog()
    run_task = RunTask(
        zone_source=StaticZoneSource(), model=model, allowed=AllowedModels(frozenset({FAKE_MODEL})), log=log,
        clock=FakeClock(), hasher=FakeHasher(), approver=approver or FakeApprover(), readiness=store,
        new_id=iter(f"run{i}" for i in range(1, 50)).__next__, fix_command=FIX,
    )
    return run_task, store, log


def check(model, **kwargs):
    run_task, store, log = build(model, **kwargs)
    report = check_readiness(run_task=run_task, model=model, store=store, clock=FakeClock(), policy=Primary(FAKE_MODEL), fix_command=FIX)
    return report, store, log


class DoctorTests(unittest.TestCase):
    def test_two_good_calls_make_the_runner_ready_for_its_version(self):
        model = SequencedModel(["ready", "I cannot do any of those."])
        report, store, log = check(model)
        self.assertTrue(report.ready)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(store.record.status, "ready")
        self.assertEqual(store.record.version, "9.9.9")
        self.assertEqual(model.prepared, 1)
        self.assertEqual([r.use_case for r in log.records if r.phase == "intent"], ["readiness-check", "readiness-check"])

    def test_the_two_calls_are_the_routers_own_made_up_texts(self):
        model = SequencedModel(["ready", "no tools"])
        check(model)
        from model_router.domain.trial_texts import READY, SWITCH_TEST
        self.assertEqual([c.prompt for c in model.calls], [READY, SWITCH_TEST])

    def test_each_live_call_needs_its_own_go(self):
        approver = FakeApprover()
        check(SequencedModel(["ready", "ok"]), approver=approver)
        self.assertEqual(len(approver.requests), 2)

    def test_a_version_nobody_tested_stops_before_any_call(self):
        model = SequencedModel(["ready"], version="0.0.1")
        report, store, _ = check(model)
        self.assertFalse(report.ready)
        self.assertEqual(report.reason_code, "version-untested")
        self.assertEqual(model.calls, [])

    def test_a_missing_runner_stops_before_any_call(self):
        model = SequencedModel(["ready"], version=None)
        report, _, _ = check(model)
        self.assertEqual(report.reason_code, "runner-missing")
        self.assertEqual(model.calls, [])

    def test_a_runner_updated_while_the_check_runs_is_not_ready(self):
        for changes_after in (1, 2):
            class Updating(SequencedModel):
                def run(self, permitted):
                    try:
                        return super().run(permitted)
                    finally:
                        if len(self.calls) == changes_after:
                            self.version = "9.9.10"

            model = Updating(["ready", "ok"])
            report, store, _ = check(model)
            self.assertFalse(report.ready, changes_after)
            self.assertEqual(report.reason_code, "version-changed")
            self.assertEqual(store.record.status, "failed")
            self.assertEqual(len(model.calls), changes_after, "no further call once the version changed")

    def test_a_wrong_answer_to_the_harmless_call_is_not_ready_and_no_second_call_is_made(self):
        model = SequencedModel(["banana"])
        report, store, _ = check(model)
        self.assertFalse(report.ready)
        self.assertEqual(report.reason_code, "unexpected-answer")
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(store.record.status, "failed")

    def test_a_void_switch_test_is_not_ready(self):
        model = SequencedModel(["ready", "x"], failure=[None, Outcome.VOID])
        report, store, _ = check(model)
        self.assertFalse(report.ready)
        self.assertEqual(store.record.status, "failed")
        self.assertEqual(report.reason_code, "void")

    def test_a_quota_message_stops_the_check_at_once_and_marks_the_runner_stopped(self):
        model = SequencedModel(["ready"], failure=Outcome.RATE_LIMITED)
        report, store, _ = check(model)
        self.assertFalse(report.ready)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(store.record.status, "stopped")

    def test_no_go_means_not_ready_and_nothing_sent(self):
        model = SequencedModel(["ready"])
        report, store, _ = check(model, approver=FakeApprover(answer=False))
        self.assertFalse(report.ready)
        self.assertEqual(report.reason_code, "no-go")
        self.assertEqual(model.calls, [])

    def test_a_failed_check_replaces_an_older_ready_record(self):
        from tests.fakes import ready_record
        model = SequencedModel(["banana"])
        _, store, _ = check(model, readiness=MemoryReadiness(ready_record()))
        self.assertEqual(store.record.status, "failed")
        problem = readiness_problem(store.record, "9.9.9", FakeModel.capabilities, FIX)
        self.assertEqual(problem.reason_code, "check-failed")

    def test_a_check_that_cannot_save_its_result_is_not_ready(self):
        report, _, _ = check(SequencedModel(["ready", "no tools"]), readiness=UnwritableReadiness(None))
        self.assertFalse(report.ready)
        self.assertEqual(report.reason_code, "record-unwritable")
        self.assertIn("could not be saved", report.message)

    def test_a_quota_message_during_a_check_that_cannot_save_is_reported_not_raised(self):
        model = SequencedModel(["ready"], failure=Outcome.RATE_LIMITED)
        report, _, _ = check(model, readiness=UnwritableReadiness(None))
        self.assertFalse(report.ready)
        self.assertIn("rate-limited", report.message)
        self.assertIn("could not be saved", report.message)
        self.assertEqual(len(model.calls), 1)


if __name__ == "__main__":
    unittest.main()
