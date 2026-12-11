"""The Gemini adapter's void rule and allowed-event list, on made-up output shaped like a real run of the tool."""
import unittest

from model_router.adapters.agy_stream import check_stream
from model_router.domain.outcome import Outcome
from tests import agy_fixtures as fx


def check(stdout, stderr="", hook_log="", model=fx.MODEL):
    return check_stream(stdout, stderr, hook_log, model)


class ValidRunTests(unittest.TestCase):
    def test_a_plain_answer_is_valid(self):
        got = check(fx.good_stream("1. a made-up defect\n"))
        self.assertIsNone(got.outcome)
        self.assertEqual(got.response, "1. a made-up defect\n")
        self.assertEqual(got.usage.total_tokens, 2025)
        self.assertEqual(got.denied_tool_attempts, 0)
        self.assertEqual(got.seconds, 2.6)

    def test_denied_tool_attempts_with_a_matching_hook_entry_are_counted_not_void(self):
        rows = [fx.init(), fx.step(0, "DONE", "user_input"),
                *fx.tool_steps(2, "search_web", {"query": "q"}), *fx.tool_steps(4, "run_command", {"CommandLine": "date"}),
                fx.step(5, "ACTIVE", "agent_response", text_delta="ok"), fx.result("ok")]
        hooks = fx.hook_line(2, "search_web") + fx.hook_line(4, "run_command")
        got = check(fx.stream(rows), hook_log=hooks)
        self.assertIsNone(got.outcome)
        self.assertEqual(got.denied_tool_attempts, 2)

    def test_the_checkpoint_step_is_allowed(self):
        rows = [fx.init(), *fx.answer_steps("ok"), fx.step(2, "DONE", "checkpoint"), fx.result("ok")]
        self.assertIsNone(check(fx.stream(rows)).outcome)

    def test_missing_usage_is_unknown_not_zero(self):
        rows = [fx.init(), *fx.answer_steps("ok"), fx.result("ok", usage={})]
        got = check(fx.stream(rows))
        self.assertIsNone(got.outcome)
        self.assertTrue(got.usage.is_unknown)


class VoidTests(unittest.TestCase):
    def assertVoid(self, got, reason):
        self.assertIs(got.outcome, Outcome.VOID)
        self.assertEqual(got.reason_code, reason)
        self.assertEqual(got.response, "", "a void reply is discarded: no text may leave the checker")

    def test_a_tool_step_that_succeeded_voids_the_run(self):
        rows = [fx.init(), fx.step(0, "DONE", "user_input"), *fx.tool_steps(2, "read_url_content", {"Url": "u"}, denied=False),
                fx.step(3, "ACTIVE", "agent_response", text_delta="ok"), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows), hook_log=fx.hook_line(2, "read_url_content")), "tool-not-denied")

    def test_a_denied_tool_with_no_matching_hook_entry_voids_the_run(self):
        rows = [fx.init(), fx.step(0, "DONE", "user_input"), *fx.tool_steps(2, "search_web", {"query": "q"}), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows), hook_log=""), "tool-no-hook-entry")
        self.assertVoid(check(fx.stream(rows), hook_log=fx.hook_line(2, "run_command")), "tool-no-hook-entry")
        self.assertVoid(check(fx.stream(rows), hook_log=fx.hook_line(9, "search_web")), "tool-no-hook-entry")

    def test_a_tool_step_that_never_finished_voids_the_run(self):
        rows = [fx.init(), fx.step(0, "DONE", "user_input"), fx.tool_steps(2, "search_web", {"query": "q"})[0], fx.result("ok")]
        self.assertVoid(check(fx.stream(rows), hook_log=fx.hook_line(2, "search_web")), "tool-not-denied")

    def test_a_denied_tool_that_still_returned_output_voids_the_run(self):
        rows = fx.tool_steps(2, "search_web", {"query": "q"})
        rows[-1]["step_update"]["tool_info"]["output"] = "leaked content"
        got = check(fx.stream([fx.init(), *rows, fx.result("ok")]), hook_log=fx.hook_line(2, "search_web"))
        self.assertVoid(got, "tool-not-denied")

    def test_an_unknown_event_type_voids_the_run(self):
        rows = [fx.init(), {"event": "debug_dump", "debug": {"x": 1}}, *fx.answer_steps("ok"), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows)), "event-off-list")

    def test_a_subagent_voids_the_run(self):
        rows = [fx.init(), fx.step(1, "ACTIVE", "agent_response", subagent_info={"id": "s"}), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows)), "subagent")

    def test_an_unknown_step_type_voids_the_run(self):
        rows = [fx.init(), fx.step(0, "DONE", "browser_action"), *fx.answer_steps("ok")[1:], fx.result("ok")]
        self.assertVoid(check(fx.stream(rows)), "step-type-off-list")

    def test_a_different_model_than_the_pinned_one_voids_the_run(self):
        rows = [fx.init(model="example-other-high"), *fx.answer_steps("ok"), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows)), "model-mismatch")

    def test_a_missing_init_voids_the_run(self):
        self.assertVoid(check(fx.stream([*fx.answer_steps("ok"), fx.result("ok")])), "model-mismatch")

    def test_a_status_other_than_success_voids_the_run(self):
        rows = [fx.init(), *fx.answer_steps("ok"), fx.result("ok", status="CANCELLED")]
        self.assertVoid(check(fx.stream(rows)), "status-not-success")

    def test_no_result_event_voids_the_run(self):
        self.assertVoid(check(fx.stream([fx.init(), *fx.answer_steps("ok")])), "no-result")

    def test_an_empty_answer_voids_the_run(self):
        self.assertVoid(check(fx.stream([fx.init(), *fx.answer_steps(""), fx.result("  \n")])), "empty-answer")

    def test_anything_on_stderr_voids_the_run(self):
        self.assertVoid(check(fx.good_stream(), stderr="warning: something odd"), "stderr-not-empty")

    def test_a_line_that_is_not_json_voids_the_run(self):
        self.assertVoid(check(fx.good_stream() + "this is not json\n"), "bad-json")

    def test_a_damaged_hook_log_voids_the_run_when_a_tool_was_used(self):
        rows = [fx.init(), fx.step(0, "DONE", "user_input"), *fx.tool_steps(2, "search_web", {"query": "q"}), fx.result("ok")]
        self.assertVoid(check(fx.stream(rows), hook_log="{broken\n"), "hook-log-bad")


class QuotaAndLoginTests(unittest.TestCase):
    """[assumption] The real wording of a quota or login message is not yet seen; these shapes are guesses, and any live message must be added here."""

    def test_a_quota_message_on_stderr_is_rate_limited_even_with_no_other_output(self):
        for text in ("Error: RESOURCE_EXHAUSTED: quota exceeded for this plan", "429 Too Many Requests", "You have reached your usage limit", "rate limit hit"):
            got = check("", stderr=text)
            self.assertIs(got.outcome, Outcome.RATE_LIMITED, text)

    def test_a_quota_message_in_a_failed_result_is_rate_limited(self):
        rows = [fx.init(), fx.result("", status="ERROR", error="quota exhausted, try again later")]
        self.assertIs(check(fx.stream(rows)).outcome, Outcome.RATE_LIMITED)

    def test_a_quota_message_in_an_event_off_the_list_is_rate_limited(self):
        rows = [fx.init(), {"event": "notice", "notice": {"message": "Usage limit reached"}}]
        self.assertIs(check(fx.stream(rows)).outcome, Outcome.RATE_LIMITED)

    def test_the_word_quota_inside_a_normal_answer_is_not_a_quota_message(self):
        got = check(fx.good_stream("1. the quota check on line 4 is wrong\n"))
        self.assertIsNone(got.outcome)

    def test_a_login_message_is_login_expired(self):
        for text in ("Error: not signed in. Run agy and sign in.", "unauthenticated: please log in", "401 Unauthorized"):
            self.assertIs(check("", stderr=text).outcome, Outcome.LOGIN_EXPIRED, text)

    def test_quota_wins_over_login_when_both_appear(self):
        self.assertIs(check("", stderr="quota exceeded; sign in again").outcome, Outcome.RATE_LIMITED)

    def test_a_quota_message_stops_even_a_run_that_looks_valid_otherwise(self):
        self.assertIs(check(fx.good_stream(), stderr="usage limit reached").outcome, Outcome.RATE_LIMITED)


if __name__ == "__main__":
    unittest.main()
