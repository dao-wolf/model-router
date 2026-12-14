"""Model access context: AllowedModels, RunnerCapabilities, ToolsOff and the refusals before dispatch (invariant 8)."""
import unittest

from model_router.domain.models import (
    AllowedModels,
    Effort,
    ModelId,
    RunnerCapabilities,
    ToolsOffGuarantee,
    Usage,
    check_dispatch,
)
from model_router.domain.zones import Refusal, RefusalCode

MODEL = ModelId("example-model-medium")
OTHER = ModelId("example-other-medium")


def capabilities(**changes):
    values = dict(
        runner_id="example-runner",
        models={MODEL: frozenset({Effort.LOW, Effort.MEDIUM})},
        tools_off=ToolsOffGuarantee.DENIED_AND_VOIDED,
        tested_versions=frozenset({"1.0.0"}),
        max_input_chars=1000,
    )
    values.update(changes)
    return RunnerCapabilities(**values)


class CheckDispatchTests(unittest.TestCase):
    def refusal(self, model=MODEL, size=10, allowed=None, caps=None, effort=Effort.MEDIUM):
        allowed = allowed or AllowedModels(frozenset({MODEL}))
        with self.assertRaises(Refusal) as caught:
            check_dispatch(model, effort, size, allowed, caps or capabilities())
        self.detail = caught.exception.detail
        return caught.exception.code

    def test_an_allowed_offered_model_passes(self):
        check_dispatch(MODEL, Effort.MEDIUM, 10, AllowedModels(frozenset({MODEL})), capabilities())

    def test_an_effort_the_model_does_not_offer_is_refused_and_the_offered_ones_are_named(self):
        self.assertIs(self.refusal(effort=Effort.XHIGH), RefusalCode.EFFORT_NOT_OFFERED)
        self.assertIn("low, medium", self.detail)

    def test_a_model_the_runner_does_not_offer_is_named_with_the_ones_it_does(self):
        self.assertIs(self.refusal(model=OTHER), RefusalCode.MODEL_NOT_OFFERED)
        self.assertIn(MODEL.value, self.detail)

    def test_effort_is_a_closed_list(self):
        with self.assertRaises(ValueError):
            Effort("turbo")

    def test_a_model_outside_allowed_models_is_refused(self):
        self.assertIs(self.refusal(model=OTHER, caps=capabilities(models={MODEL: frozenset({Effort.MEDIUM}), OTHER: frozenset({Effort.MEDIUM})})), RefusalCode.MODEL_NOT_ALLOWED)

    def test_an_empty_allowed_list_refuses_everything(self):
        self.assertIs(self.refusal(allowed=AllowedModels(frozenset())), RefusalCode.MODEL_NOT_ALLOWED)

    def test_a_model_the_runner_does_not_offer_is_refused(self):
        allowed = AllowedModels(frozenset({OTHER}))
        self.assertIs(self.refusal(model=OTHER, allowed=allowed), RefusalCode.MODEL_NOT_OFFERED)

    def test_a_runner_that_cannot_turn_tools_off_is_refused(self):
        self.assertIs(self.refusal(caps=capabilities(tools_off=ToolsOffGuarantee.NONE)), RefusalCode.TOOLS_CANNOT_BE_OFF)

    def test_a_text_longer_than_the_runner_takes_is_refused(self):
        self.assertIs(self.refusal(size=1001), RefusalCode.TOO_LONG_FOR_RUNNER)
        check_dispatch(MODEL, Effort.MEDIUM, 1000, AllowedModels(frozenset({MODEL})), capabilities())

    def test_tools_off_by_removal_or_by_denial_both_count(self):
        self.assertTrue(capabilities(tools_off=ToolsOffGuarantee.REMOVED).can_turn_all_tools_off)
        self.assertTrue(capabilities(tools_off=ToolsOffGuarantee.DENIED_AND_VOIDED).can_turn_all_tools_off)
        self.assertFalse(capabilities(tools_off=ToolsOffGuarantee.NONE).can_turn_all_tools_off)


class UsageTests(unittest.TestCase):
    def test_unknown_usage_is_explicit(self):
        self.assertTrue(Usage.unknown().is_unknown)
        self.assertEqual(Usage.unknown().as_record(), {"input_tokens": "unknown", "output_tokens": "unknown", "total_tokens": "unknown"})

    def test_known_usage_is_kept_as_numbers(self):
        usage = Usage(input_tokens=5, output_tokens=2, total_tokens=7)
        self.assertEqual(usage.as_record(), {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7})

    def test_negative_or_non_integer_counts_are_refused(self):
        for bad in (-1, 1.5, "7", True):
            with self.assertRaises(ValueError):
                Usage(input_tokens=bad, output_tokens=1, total_tokens=1)


if __name__ == "__main__":
    unittest.main()
