"""Usage context: the call record never holds text, and every field is short and plain."""
import json
import unittest

from model_router.domain.models import Usage
from model_router.domain.usage import CallRecord


def record(**changes):
    values = dict(
        phase="intent", run_id="r1", at="2026-12-10T20:00:00Z", use_case="code-review", policy="primary",
        runner="example-runner", model="example-model-medium", effort="medium", zone="public",
        tools_off_proof="example-proof", usage=Usage.unknown(), text_chars=12, text_hash="ab12", outcome="",
        reason_code="", denied_tool_attempts=0, purpose="",
    )
    values.update(changes)
    return CallRecord(**values)


class CallRecordTests(unittest.TestCase):
    def test_a_line_is_one_json_object_with_known_fields_only(self):
        line = record().to_json_line()
        self.assertNotIn("\n", line)
        self.assertEqual(
            set(json.loads(line)),
            {"phase", "run_id", "at", "use_case", "policy", "runner", "model", "effort", "zone", "tools_off_proof", "usage",
             "text_chars", "text_hash", "outcome", "reason_code", "denied_tool_attempts", "purpose"},
        )

    def test_the_purpose_is_the_one_field_that_takes_a_short_line_of_words(self):
        self.assertEqual(json.loads(record(purpose="a made-up label, 2 of 3").to_json_line())["purpose"], "a made-up label, 2 of 3")
        for bad in ("x" * 81, "two\nlines", "an \x1b escape"):
            with self.assertRaises(ValueError):
                record(purpose=bad)

    def test_it_always_has_a_model_and_token_counts_or_unknown(self):
        data = json.loads(record().to_json_line())
        self.assertEqual(data["model"], "example-model-medium")
        self.assertEqual(data["usage"]["total_tokens"], "unknown")
        data = json.loads(record(usage=Usage(1, 2, 3)).to_json_line())
        self.assertEqual(data["usage"], {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3})

    def test_free_text_cannot_be_smuggled_into_any_field(self):
        smuggled = "the text of the document"
        for field in ("run_id", "use_case", "policy", "runner", "model", "zone", "tools_off_proof", "outcome", "reason_code", "text_hash", "at"):
            with self.assertRaises(ValueError, msg=field):
                record(**{field: smuggled})

    def test_a_model_is_required(self):
        with self.assertRaises(ValueError):
            record(model="")

    def test_the_phase_is_intent_or_outcome(self):
        record(phase="outcome", outcome="done")
        with self.assertRaises(ValueError):
            record(phase="note")

    def test_counts_must_be_whole_and_not_negative(self):
        for bad in (-1, 1.5, "3", True):
            with self.assertRaises(ValueError):
                record(text_chars=bad)
            with self.assertRaises(ValueError):
                record(denied_tool_attempts=bad)


if __name__ == "__main__":
    unittest.main()
