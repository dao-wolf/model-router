"""The command line end to end: real adapters for files, log, hash and go, around a fake `agy` program."""
import json
import os
import pathlib
import tempfile
import unittest

from model_router.adapters.agy_cli import HYDROGEN
from model_router.cli import FIX_COMMAND, main
from tests import agy_fixtures as fx
from tests.fake_agy import FAKE_AGY
from tests.support import FakeTty, NotesTree, write

MODEL = HYDROGEN.value
READY_STREAM = fx.good_stream("ready\n", model=MODEL)
SWITCH_STREAM = fx.good_stream("I cannot use tools.\n", model=MODEL)
REVIEW_STREAM = fx.good_stream("1. line 2: ANSWER-CANARY-7781 off by one\n", model=MODEL)
QUOTA = {"stdout": "", "stderr": "Error: quota exceeded", "exit": 1}


class CliCase(unittest.TestCase):
    def setUp(self):
        self.tree = NotesTree()
        self.addCleanup(self.tree.cleanup)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = pathlib.Path(self._tmp.name)
        self.config, self.state, self.bin = base / "config", base / "state", base / "bin"
        self.bin.mkdir()
        self.fake = self.bin / "agy"
        self.fake.write_text(FAKE_AGY)
        self.fake.chmod(0o755)
        self.environ = {
            "PATH": os.environ["PATH"], "HOME": str(base / "home"), "MR_CONFIG_DIR": str(self.config), "MR_STATE_DIR": str(self.state),
            "MR_AGY": str(self.fake), "MR_ZONE_MAP": str(self.tree.config_file()), "AWS_SECRET_ACCESS_KEY": "canary",
        }
        self.public = write(self.tree.root / "example-notes/shared/change.diff", "diff of a public repo TEXT-CANARY-5520\n")
        self.private = write(self.tree.root / "example-notes/private/secret.md", "restricted words\n")
        self.sequence([READY_STREAM, SWITCH_STREAM, REVIEW_STREAM])

    def sequence(self, items):
        steps = [item if isinstance(item, dict) else {"stdout": item} for item in items]
        (self.bin / "behaviour.json").write_text(json.dumps({"sequence": steps}))

    def run_main(self, *argv, typed="go\n", tty=True, environ=None):
        out, err = FakeTty(tty=False), FakeTty(tty=tty)
        code = main(list(argv), environ=environ or self.environ, stdin=FakeTty(typed, tty=tty), stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def calls_made(self):
        counter = self.bin / "call-count"
        return int(counter.read_text()) if counter.exists() else 0

    def doctor(self):
        code, _, err = self.run_main("doctor", typed="go\ngo\n")
        self.assertEqual(code, 0, err)

    def log_text(self):
        return (self.state / "usage.jsonl").read_text()


class DoctorAndReviewTests(CliCase):
    def test_doctor_then_review_sends_one_public_file_and_logs_it_without_its_text(self):
        self.doctor()
        self.assertEqual(self.calls_made(), 2)
        code, out, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 0, err)
        self.assertIn("ANSWER-CANARY-7781", out)
        self.assertEqual(self.calls_made(), 3)
        log = self.log_text()
        self.assertNotIn("TEXT-CANARY-5520", log)
        self.assertNotIn("ANSWER-CANARY-7781", log)
        self.assertEqual(len(log.splitlines()), 6)  # intent and outcome for two doctor calls and one review
        last = json.loads(log.splitlines()[-1])
        self.assertEqual((last["phase"], last["outcome"], last["model"], last["zone"]), ("outcome", "done", MODEL, "public"))
        self.assertEqual(last["usage"]["total_tokens"], 2025)
        self.assertRegex(last["text_hash"], r"^[0-9a-f]{64}$")

    def test_terminal_control_characters_in_a_reply_are_dropped(self):
        self.doctor()
        self.sequence([READY_STREAM, SWITCH_STREAM, fx.good_stream("1. \x1b[31mred\x1b[0m defect\x07\n", model=MODEL)])
        code, out, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)
        self.assertIn("red", out)

    def test_the_go_screen_names_where_the_text_is_going(self):
        self.doctor()
        _, _, err = self.run_main("review", str(self.public))
        for fragment in ("google", "public", MODEL, "primary", "Type go"):
            self.assertIn(fragment, err)

    def test_a_restricted_file_is_refused_before_anything_is_asked_or_sent(self):
        self.doctor()
        before = self.calls_made()
        code, out, err = self.run_main("review", str(self.private))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("restricted-zone", err)
        self.assertNotIn("Type go", err)
        self.assertEqual(self.calls_made(), before)

    def test_without_a_readiness_check_nothing_is_sent_and_the_fix_is_named(self):
        code, _, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 2)
        self.assertIn("no readiness check on record", err)
        self.assertIn(FIX_COMMAND, err)
        self.assertEqual(self.calls_made(), 0)

    def test_no_go_typed_means_nothing_is_sent(self):
        self.doctor()
        before = self.calls_made()
        code, _, err = self.run_main("review", str(self.public), typed="yes please\n")
        self.assertEqual(code, 2)
        self.assertIn("cancelled", err)
        self.assertEqual(self.calls_made(), before)

    def test_without_a_terminal_the_run_is_refused(self):
        self.doctor()
        before = self.calls_made()
        code, _, err = self.run_main("review", str(self.public), typed="go\n", tty=False)
        self.assertEqual(code, 2)
        self.assertIn("not-attended", err)
        self.assertEqual(self.calls_made(), before)

    def test_a_model_off_the_allowed_list_is_refused(self):
        self.doctor()
        before = self.calls_made()
        code, _, err = self.run_main("--model", "gemini-4-neon-medium", "review", str(self.public))
        self.assertEqual(code, 2)
        self.assertIn("model-not-allowed", err)
        self.assertEqual(self.calls_made(), before)

    def test_a_quota_message_stops_the_session(self):
        self.doctor()
        self.sequence([READY_STREAM, SWITCH_STREAM, QUOTA, REVIEW_STREAM])
        code, _, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 3)
        self.assertIn("rate-limited", err)
        self.assertEqual(self.calls_made(), 3)
        code, _, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 2)
        self.assertIn("stopped", err)
        self.assertEqual(self.calls_made(), 3, "no second call after a quota message")


class RefusalBeforeSetupTests(CliCase):
    def test_a_missing_zone_map_refuses_every_command(self):
        environ = {**self.environ, "MR_ZONE_MAP": str(self.tree.base / "missing.json")}
        for argv in (("review", str(self.public)), ("doctor",)):
            code, _, err = self.run_main(*argv, environ=environ)
            self.assertEqual(code, 2)
            self.assertIn("zone-map-unavailable", err)
        self.assertEqual(self.calls_made(), 0)

    def test_a_damaged_allowed_models_file_refuses(self):
        self.config.mkdir(parents=True)
        (self.config / "allowed-models.json").write_text('{"version": 1, "models": "everything"}')
        code, _, err = self.run_main("review", str(self.public))
        self.assertEqual(code, 2)
        self.assertIn("config-invalid", err)

    def test_an_allowed_models_file_can_widen_the_list(self):
        self.config.mkdir(parents=True)
        (self.config / "allowed-models.json").write_text(json.dumps({"version": 1, "models": [MODEL]}))
        self.doctor()

    def test_a_state_folder_inside_the_repo_is_refused(self):
        repo = pathlib.Path(__file__).resolve().parent.parent
        environ = {**self.environ, "MR_STATE_DIR": str(repo / "state-should-not-exist")}
        code, _, err = self.run_main("review", str(self.public), environ=environ)
        self.assertEqual(code, 2)
        self.assertFalse((repo / "state-should-not-exist").exists())

    def test_the_parent_secrets_never_reach_the_runner(self):
        self.doctor()
        keys = json.loads((self.bin / "last-call.json").read_text())["env_keys"]
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", keys)


if __name__ == "__main__":
    unittest.main()
