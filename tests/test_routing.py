"""Routing context: tasks, Primary routing, the Run aggregate and its closed list of outcomes."""
import unittest

from model_router.domain.models import ModelId
from model_router.domain.outcome import Outcome
from model_router.domain.routing import CODE_REVIEW, Primary, Run, RunAlreadyEnded, Task
from model_router.domain.zones import Refusal, RefusalCode, TrialText, Zone, ZonedText

MODEL = ModelId("example-model-medium")
OTHER = ModelId("example-other-medium")


def task(text="a made-up diff"):
    return Task(use_case=CODE_REVIEW, source=ZonedText(zone=Zone.PUBLIC, text=text))


class OutcomeTests(unittest.TestCase):
    def test_the_list_is_closed_and_matches_the_adr(self):
        self.assertEqual(
            {o.value for o in Outcome},
            {"refused", "done", "void", "timed-out", "rate-limited", "login-expired", "not-ready", "cancelled"},
        )


class ModelIdTests(unittest.TestCase):
    def test_a_plain_name_is_accepted(self):
        self.assertEqual(ModelId("example-model-medium").value, "example-model-medium")

    def test_names_that_could_be_flags_or_shell_are_refused(self):
        for bad in ("", "-x", "--model", "a b", "a;b", "a\nb", "$(x)", "x" * 100):
            with self.assertRaises(ValueError, msg=bad):
                ModelId(bad)


class TaskTests(unittest.TestCase):
    def test_the_prompt_holds_the_use_case_instruction_and_the_text(self):
        prompt = task("THE-TEXT").prompt()
        self.assertIn("THE-TEXT", prompt)
        self.assertIn(CODE_REVIEW.instruction, prompt)

    def test_a_trial_text_is_sent_as_it_is(self):
        trial = Task(use_case=CODE_REVIEW, source=TrialText(name="ready", text="Reply with the single word ready."))
        self.assertEqual(trial.prompt(), "Reply with the single word ready.")


class PrimaryTests(unittest.TestCase):
    def test_it_assigns_the_task_to_its_one_model(self):
        (assignment,) = Primary(MODEL).assign(task())
        self.assertEqual(assignment.model, MODEL)

    def test_the_same_task_twice_gives_the_same_assignment(self):
        policy = Primary(MODEL)
        self.assertEqual(policy.assign(task()), policy.assign(task()))

    def test_a_fallback_list_is_refused_until_a_later_slice_decides_what_triggers_it(self):
        with self.assertRaises(Refusal) as caught:
            Primary(MODEL, fallback=(OTHER,))
        self.assertIs(caught.exception.code, RefusalCode.BAD_POLICY)

    def test_it_has_a_name_for_the_log(self):
        self.assertEqual(Primary(MODEL).name, "primary")


class RunTests(unittest.TestCase):
    def test_a_run_ends_in_exactly_one_outcome(self):
        run = Run(run_id="r1", task=task())
        self.assertIsNone(run.outcome)
        run.end(Outcome.DONE)
        self.assertIs(run.outcome, Outcome.DONE)
        with self.assertRaises(RunAlreadyEnded):
            run.end(Outcome.VOID)
        self.assertIs(run.outcome, Outcome.DONE)

    def test_only_an_outcome_from_the_list_ends_a_run(self):
        run = Run(run_id="r1", task=task())
        with self.assertRaises(TypeError):
            run.end("done")  # type: ignore[arg-type]

    def test_a_reason_code_is_short_and_plain(self):
        run = Run(run_id="r1", task=task())
        with self.assertRaises(ValueError):
            run.end(Outcome.REFUSED, reason_code="a whole sentence with the text in it")
        run.end(Outcome.REFUSED, reason_code="restricted-zone")
        self.assertEqual(run.reason_code, "restricted-zone")


if __name__ == "__main__":
    unittest.main()
