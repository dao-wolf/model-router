"""The readiness check: static checks first, then two live trial calls (a harmless one and a tools-off switch test)."""
import unittest
from dataclasses import replace

from model_router.app.doctor import PlannedGo, check_readiness, check_readiness_batch
from model_router.app.ports import GoRequest
from model_router.app.run_task import RunTask
from model_router.domain.models import AllowedModels, Effort, ToolsOffGuarantee
from model_router.domain.outcome import Outcome
from model_router.domain.readiness import readiness_problem
from model_router.domain.routing import Primary
from model_router.domain.trial_texts import READY, SWITCH_TEST
from model_router.domain.zones import Refusal, RefusalCode
from tests.fakes import (
    FAKE_MODEL, FAKE_OTHER, FakeApprover, FakeClock, FakeHasher, FakeModel, MemoryLog, MemoryReadiness, StaticZoneSource,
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


class DenyingModel(SequencedModel):
    """A runner that can only deny its tools, as the Gemini adapter does. Its switch test reports denied attempts."""

    capabilities = replace(FakeModel.capabilities, tools_off=ToolsOffGuarantee.DENIED_AND_VOIDED)

    def __init__(self, answers, switch_denied=1, **kwargs):
        super().__init__(answers, **kwargs)
        self.switch_denied = switch_denied

    def run(self, permitted):
        reply = super().run(permitted)
        return replace(reply, denied_tool_attempts=self.switch_denied if permitted.prompt == SWITCH_TEST else 0)


def build(model, approver=None, readiness=None):
    store = readiness if readiness is not None else MemoryReadiness(None)
    log = MemoryLog()
    run_task = RunTask(
        zone_source=StaticZoneSource(), model=model, allowed=AllowedModels(frozenset({FAKE_MODEL, FAKE_OTHER})), log=log,
        clock=FakeClock(), hasher=FakeHasher(), approver=approver or FakeApprover(), readiness=store,
        new_id=iter(f"run{i}" for i in range(1, 50)).__next__, fix_command=FIX,
    )
    return run_task, store, log


def check(model, policy=None, **kwargs):
    run_task, store, log = build(model, **kwargs)
    report = check_readiness(run_task=run_task, model=model, store=store, clock=FakeClock(), policy=policy or Primary(FAKE_MODEL), fix_command=FIX)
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
        self.assertIn("tested versions in the code", report.message)
        self.assertEqual(model.calls, [])

    def test_a_pass_is_recorded_for_the_model_checked_and_no_other(self):
        report, store, _ = check(SequencedModel(["ready", "no tools"]))
        self.assertIn(FAKE_MODEL.value, report.message)
        self.assertEqual(store.last("fake-runner", FAKE_MODEL.value, "medium").status, "ready")
        self.assertIsNone(store.last("fake-runner", FAKE_MODEL.value, "low"))
        self.assertIsNone(store.last("fake-runner", FAKE_OTHER.value, "medium"))

    def test_a_failed_check_of_one_model_leaves_another_models_pass_alone(self):
        from tests.fakes import ready_record
        _, store, _ = check(SequencedModel(["banana"]), policy=Primary(FAKE_OTHER), readiness=MemoryReadiness(ready_record()))
        self.assertEqual(store.last("fake-runner", FAKE_MODEL.value, "medium").status, "ready")
        self.assertEqual(store.last("fake-runner", FAKE_OTHER.value, "medium").status, "failed")

    def test_an_effort_the_model_does_not_offer_is_refused_without_a_call_or_a_record(self):
        from tests.fakes import ready_record
        model = SequencedModel(["ready"])
        report, store, log = check(model, policy=Primary(FAKE_MODEL, effort=Effort.MAX), readiness=MemoryReadiness(ready_record()))
        self.assertEqual((report.ready, report.reason_code), (False, "effort-not-offered"))
        self.assertEqual((model.calls, log.records), ([], []))
        self.assertEqual(store.last("fake-runner", FAKE_MODEL.value, "medium").status, "ready")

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
        problem = readiness_problem(store.record, "9.9.9", FakeModel.capabilities, FAKE_MODEL.value, FIX)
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



class SwitchTestMustTryAToolTests(unittest.TestCase):
    def test_a_switch_test_where_no_tool_was_tried_admits_nothing(self):
        report, store, _ = check(DenyingModel(["ready", "I will not do that."], switch_denied=0))
        self.assertFalse(report.ready)
        self.assertEqual(report.reason_code, "no-tool-tried")
        self.assertIn("tried no tool", report.message)
        self.assertEqual(store.record.status, "failed")

    def test_a_denied_attempt_makes_the_switch_test_count(self):
        report, store, _ = check(DenyingModel(["ready", "no"]))
        self.assertTrue(report.ready, report.message)
        self.assertEqual(store.record.status, "ready")

    def test_a_runner_started_without_tools_has_nothing_to_deny(self):
        report, _, _ = check(SequencedModel(["ready", "no tools"]))
        self.assertTrue(report.ready, report.message)

    def test_the_report_carries_each_calls_outcome_tokens_and_denied_attempts(self):
        report, _, _ = check(DenyingModel(["ready", "no"], switch_denied=2))
        self.assertEqual([(c.outcome, c.tokens, c.denied_tool_attempts) for c in report.calls], [(Outcome.DONE, 15, 0), (Outcome.DONE, 15, 2)])


POLICIES = [Primary(FAKE_MODEL), Primary(FAKE_MODEL, effort=Effort.LOW), Primary(FAKE_OTHER, effort=Effort.HIGH)]


class BatchDoctorTests(unittest.TestCase):
    def run_batch(self, model=None, policies=POLICIES, approver=None, readiness=None):
        model = model or DenyingModel(["ready", "no tools"] * 3)
        approver = approver or FakeApprover()
        run_task, store, log = build(model, approver=approver, readiness=readiness)
        report = check_readiness_batch(run_task=run_task, model=model, store=store, clock=FakeClock(), policies=policies,
                                       fix_command=FIX, approver=approver)
        return report, model, approver, store, log

    def test_one_go_covers_every_call_and_every_call_is_shown_before_it(self):
        report, model, approver, _, log = self.run_batch()
        self.assertEqual(len(approver.batches), 1)
        self.assertEqual(approver.requests, [], "no call asked for a go of its own")
        shown = approver.batches[0]
        self.assertEqual(len(shown), 6)
        self.assertEqual([(r.model, r.effort) for r in shown[::2]], [(FAKE_MODEL.value, "medium"), (FAKE_MODEL.value, "low"), (FAKE_OTHER.value, "high")])
        self.assertEqual([(r.source, r.text_chars) for r in shown[:2]], [("trial text ready", len(READY)), ("trial text switch-test", len(SWITCH_TEST))])
        self.assertEqual([c.prompt for c in model.calls], [READY, SWITCH_TEST] * 3)
        self.assertTrue(report.ready)
        self.assertEqual([row.report.ready for row in report.rows], [True, True, True])
        self.assertEqual(len(log.records), 12, "an intent and an outcome line for each call")

    def test_each_id_is_admitted_for_its_own_model_and_effort_only(self):
        _, _, _, store, _ = self.run_batch()
        self.assertEqual(store.last("fake-runner", FAKE_OTHER.value, "high").status, "ready")
        self.assertIsNone(store.last("fake-runner", FAKE_OTHER.value, "medium"))

    def test_no_go_sends_nothing_and_records_nothing(self):
        report, model, _, store, log = self.run_batch(approver=FakeApprover(answer=False))
        self.assertEqual((report.ready, report.reason_code), (False, "no-go"))
        self.assertEqual((model.calls, log.records, store.record), ([], [], None))

    def test_nobody_at_a_terminal_means_nothing_is_sent(self):
        report, model, _, _, _ = self.run_batch(approver=FakeApprover(raises=Refusal(RefusalCode.NOT_ATTENDED, "no terminal")))
        self.assertEqual((report.reason_code, model.calls), ("not-attended", []))

    def test_an_id_the_runner_does_not_offer_refuses_the_whole_batch_before_the_go(self):
        report, model, approver, _, _ = self.run_batch(policies=[Primary(FAKE_MODEL), Primary(FAKE_OTHER, effort=Effort.LOW)])
        self.assertEqual(report.reason_code, "effort-not-offered")
        self.assertEqual((approver.batches, model.calls), ([], []))

    def test_an_untested_version_refuses_the_batch_and_names_the_code_change(self):
        report, model, approver, _, _ = self.run_batch(model=DenyingModel(["ready"], version="0.0.1"))
        self.assertEqual(report.reason_code, "version-untested")
        self.assertIn("tested versions in the code", report.message)
        self.assertEqual((approver.batches, model.calls), ([], []))

    def test_the_same_id_twice_or_none_at_all_is_refused(self):
        for policies in ([Primary(FAKE_MODEL), Primary(FAKE_MODEL)], []):
            report, _, approver, _, _ = self.run_batch(policies=policies)
            self.assertEqual(report.reason_code, "bad-policy")
            self.assertEqual(approver.batches, [])

    def test_a_quota_message_stops_the_batch_and_the_rest_are_not_run(self):
        model = DenyingModel(["ready", "no tools"], failure=[None, None, Outcome.RATE_LIMITED, None])
        report, model, _, store, _ = self.run_batch(model=model)
        self.assertEqual(len(model.calls), 3)
        self.assertTrue(report.rows[0].report.ready)
        self.assertEqual(report.rows[1].report.reason_code, "rate-limited")
        self.assertIsNone(report.rows[2].report)
        self.assertEqual((report.ready, report.reason_code), (False, "rate-limited"))
        self.assertEqual(store.last("fake-runner", FAKE_MODEL.value, "medium").status, "stopped")

    def test_a_failed_id_is_not_admitted_and_the_others_still_run(self):
        report, model, _, _, _ = self.run_batch(model=DenyingModel(["ready", "no tools", "banana", "ready", "no tools"]))
        self.assertEqual([row.report.ready for row in report.rows], [True, False, True])
        self.assertEqual(report.rows[1].report.reason_code, "unexpected-answer")
        self.assertEqual(len(model.calls), 5)
        self.assertFalse(report.ready)

    def test_a_runner_updated_during_the_batch_stops_it(self):
        class Updating(DenyingModel):
            def run(self, permitted):
                try:
                    return super().run(permitted)
                finally:
                    if len(self.calls) == 2:
                        self.version = "9.9.10"

        report, model, _, _, _ = self.run_batch(model=Updating(["ready", "no tools"]))
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(report.rows[0].report.reason_code, "version-changed")
        self.assertEqual([row.report for row in report.rows[1:]], [None, None])
        self.assertEqual(report.reason_code, "version-changed")

    def test_a_runner_updated_between_two_ids_stops_the_rest_even_on_a_tested_version(self):
        class Updating(DenyingModel):
            capabilities = replace(DenyingModel.capabilities, tested_versions=DenyingModel.capabilities.tested_versions | {"9.9.10"})

        model = Updating(["ready", "no tools"])

        class UpdatedAfterTheFirstPass(MemoryReadiness):
            def save(self, record):
                super().save(record)
                if record.status == "ready":
                    model.version = "9.9.10"  # after the first id's result, before the second id's calls

        report, model, _, _, _ = self.run_batch(model=model, readiness=UpdatedAfterTheFirstPass())
        self.assertEqual(len(model.calls), 2, "nothing more is sent once the runner has changed")
        self.assertTrue(report.rows[0].report.ready)
        self.assertEqual([row.report for row in report.rows[1:]], [None, None])
        self.assertEqual(report.reason_code, "version-changed")


class PlannedGoTests(unittest.TestCase):
    SHOWN = GoRequest(vendor="v", plan="p", data_use="unknown", runner_id="r", model="m", effort="medium", zone="public",
                      text_chars=33, policy="primary", use_case="readiness-check", source="trial text ready")

    def test_it_says_yes_only_to_a_call_that_was_shown_and_only_once(self):
        go = PlannedGo([self.SHOWN])
        self.assertFalse(go.ask(replace(self.SHOWN, model="other")))
        self.assertFalse(go.ask(replace(self.SHOWN, source="file", text_chars=33)))
        self.assertTrue(go.ask(self.SHOWN))
        self.assertFalse(go.ask(self.SHOWN))

    def test_it_never_approves_another_batch(self):
        self.assertFalse(PlannedGo([self.SHOWN]).ask_many([self.SHOWN]))


if __name__ == "__main__":
    unittest.main()
