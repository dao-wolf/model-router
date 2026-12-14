"""Small adapters: usage log file, keyed hash, clock, readiness store, terminal go, child environment."""
import io
import json
import os
import pathlib
import stat
import tempfile
import unittest

from model_router.adapters.child_env import ALWAYS_ALLOWED, build_child_env
from model_router.adapters.state_files import JsonReadinessStore, KeyedHasher, SystemClock
from model_router.adapters.terminal_go import TerminalGo
from model_router.adapters.usage_jsonl import JsonlUsageLog
from model_router.app.ports import GoRequest
from model_router.domain.models import Usage
from model_router.domain.readiness import ReadinessRecord, ReadinessWriteError
from model_router.domain.usage import CallRecord, LogWriteError
from model_router.domain.zones import Refusal, RefusalCode

REPO = pathlib.Path(__file__).resolve().parent.parent


def record(**changes):
    values = dict(
        phase="intent", run_id="r1", at="2026-12-10T20:00:00Z", use_case="code-review", policy="primary",
        runner="example-runner", model="example-model-medium", effort="medium", zone="public", tools_off_proof="example-proof",
        usage=Usage.unknown(), text_chars=12, text_hash="ab12", outcome="", reason_code="", denied_tool_attempts=0,
    )
    values.update(changes)
    return CallRecord(**values)


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)


class JsonlUsageLogTests(TempDirCase):
    def test_lines_are_appended_one_per_record(self):
        log = JsonlUsageLog(self.dir / "state" / "usage.jsonl")
        log.append(record())
        log.append(record(phase="outcome", outcome="done"))
        lines = (self.dir / "state" / "usage.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["phase"] for line in lines], ["intent", "outcome"])

    def test_it_never_truncates_what_is_already_there(self):
        path = self.dir / "usage.jsonl"
        path.write_text('{"old":1}\n')
        JsonlUsageLog(path).append(record())
        self.assertEqual(path.read_text().splitlines()[0], '{"old":1}')
        self.assertEqual(len(path.read_text().splitlines()), 2)

    def test_the_file_and_folder_are_private_to_the_user(self):
        path = self.dir / "state" / "usage.jsonl"
        JsonlUsageLog(path).append(record())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_a_log_inside_the_repository_is_refused(self):
        with self.assertRaises(Refusal) as caught:
            JsonlUsageLog(REPO / "logs" / "usage.jsonl")
        self.assertIs(caught.exception.code, RefusalCode.LOG_UNWRITABLE)

    def test_a_log_that_cannot_be_written_raises_log_write_error(self):
        blocker = self.dir / "file-not-folder"
        blocker.write_text("x")
        with self.assertRaises(LogWriteError):
            JsonlUsageLog(blocker / "usage.jsonl").append(record())

    def test_a_symlinked_log_file_is_not_followed(self):
        target = self.dir / "target.jsonl"
        target.write_text("")
        link = self.dir / "usage.jsonl"
        os.symlink(target, link)
        with self.assertRaises(LogWriteError):
            JsonlUsageLog(link).append(record())
        self.assertEqual(target.read_text(), "")


class KeyedHasherTests(TempDirCase):
    def test_the_same_text_gives_the_same_hash_and_another_text_another_hash(self):
        hasher = KeyedHasher(self.dir / "key")
        self.assertEqual(hasher.keyed_hash("abc"), hasher.keyed_hash("abc"))
        self.assertNotEqual(hasher.keyed_hash("abc"), hasher.keyed_hash("abd"))

    def test_the_hash_depends_on_the_key_so_short_text_cannot_be_guessed_from_the_log(self):
        first = KeyedHasher(self.dir / "key1").keyed_hash("abc")
        second = KeyedHasher(self.dir / "key2").keyed_hash("abc")
        self.assertNotEqual(first, second)
        import hashlib
        self.assertNotEqual(first, hashlib.sha256(b"abc").hexdigest())

    def test_the_key_is_made_once_kept_private_and_reused(self):
        path = self.dir / "cfg" / "key"
        first = KeyedHasher(path).keyed_hash("abc")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(KeyedHasher(path).keyed_hash("abc"), first)

    def test_a_key_inside_the_repository_is_refused(self):
        with self.assertRaises(Refusal):
            KeyedHasher(REPO / "key")

    def test_a_key_that_is_too_short_is_refused(self):
        path = self.dir / "key"
        path.write_bytes(b"short")
        with self.assertRaises(Refusal):
            KeyedHasher(path)

    def test_the_hash_is_a_plain_code_that_fits_the_log(self):
        value = KeyedHasher(self.dir / "key").keyed_hash("text with spaces")
        self.assertRegex(value, r"^[0-9a-f]{64}$")


class ClockTests(unittest.TestCase):
    def test_the_time_is_utc_with_a_z(self):
        self.assertRegex(SystemClock().now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class ReadinessStoreTests(TempDirCase):
    def test_a_saved_record_is_read_back(self):
        store = JsonReadinessStore(self.dir / "state" / "readiness.json")
        rec = ReadinessRecord("runner-a", "1.2.3", "ready", "2026-12-10T20:00:00Z", model="model-a", effort="high")
        store.save(rec)
        self.assertEqual(JsonReadinessStore(self.dir / "state" / "readiness.json").last("runner-a", "model-a", "high"), rec)
        self.assertIsNone(store.last("runner-b", "model-a", "high"))
        self.assertIsNone(store.last("runner-a", "model-b", "high"))
        self.assertIsNone(store.last("runner-a", "model-a", "low"))

    def test_runners_do_not_overwrite_each_other(self):
        store = JsonReadinessStore(self.dir / "readiness.json")
        store.save(ReadinessRecord("a", "1", "ready", "t", model="m", effort="e"))
        store.save(ReadinessRecord("b", "2", "stopped", "t", "rate-limited"))
        self.assertEqual(store.last("a", "m", "e").version, "1")
        self.assertEqual(store.last("b", "m", "e").reason_code, "rate-limited")

    def test_a_stop_covers_every_model_until_a_model_passes_again(self):
        path = self.dir / "readiness.json"
        store = JsonReadinessStore(path)
        store.save(ReadinessRecord("a", "1", "ready", "t", model="m", effort="e"))
        store.save(ReadinessRecord("a", "1", "stopped", "t", "rate-limited"))
        store.save(ReadinessRecord("a", "1", "failed", "t", "void", model="n", effort="e"))
        self.assertEqual(JsonReadinessStore(path).last("a", "m", "e").status, "stopped")
        store.save(ReadinessRecord("a", "1", "ready", "t", model="n", effort="e"))
        self.assertEqual(store.last("a", "m", "e").status, "ready")

    def test_a_damaged_stop_means_no_model_is_ready(self):
        path = self.dir / "readiness.json"
        store = JsonReadinessStore(path)
        store.save(ReadinessRecord("a", "1", "ready", "t", model="m", effort="e"))
        data = json.loads(path.read_text())
        data["a"]["stop"] = {"status": "stopped"}
        path.write_text(json.dumps(data))
        self.assertIsNone(store.last("a", "m", "e"))

    def test_a_record_written_before_per_model_checks_keeps_a_stop_but_passes_no_model(self):
        path = self.dir / "readiness.json"
        old = {"runner_id": "a", "version": "1", "status": "stopped", "checked_at": "t", "reason_code": "rate-limited"}
        path.write_text(json.dumps({"a": old}))
        self.assertEqual(JsonReadinessStore(path).last("a", "m", "e").status, "stopped")
        path.write_text(json.dumps({"a": {**old, "status": "ready", "reason_code": ""}}))
        self.assertIsNone(JsonReadinessStore(path).last("a", "m", "e"))

    def test_a_missing_or_damaged_file_means_no_record_never_ready(self):
        path = self.dir / "readiness.json"
        self.assertIsNone(JsonReadinessStore(path).last("a", "m", "e"))
        path.write_text("{broken")
        self.assertIsNone(JsonReadinessStore(path).last("a", "m", "e"))
        path.write_text(json.dumps({"a": {"stop": None, "checks": [{"runner_id": "a", "version": 5, "status": "ready", "checked_at": "t", "model": "m", "effort": "e"}]}}))
        self.assertIsNone(JsonReadinessStore(path).last("a", "m", "e"))
        path.write_text(json.dumps({"a": {"stop": None, "checks": "all"}}))
        self.assertIsNone(JsonReadinessStore(path).last("a", "m", "e"))

    def test_the_file_is_private(self):
        path = self.dir / "readiness.json"
        JsonReadinessStore(path).save(ReadinessRecord("a", "1", "ready", "t", model="m", effort="e"))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_a_record_that_cannot_be_written_raises_the_domain_error(self):
        blocker = self.dir / "not-a-folder"
        blocker.write_text("x")
        with self.assertRaises(ReadinessWriteError):
            JsonReadinessStore(blocker / "readiness.json").save(ReadinessRecord("a", "1", "stopped", "t", "rate-limited"))

    def test_a_store_inside_the_repository_is_refused(self):
        with self.assertRaises(Refusal):
            JsonReadinessStore(REPO / "readiness.json")


class FakeTty(io.StringIO):
    def __init__(self, text="", tty=True):
        super().__init__(text)
        self._tty = tty

    def isatty(self):
        return self._tty


def go_request():
    return GoRequest(vendor="example-vendor", plan="example-plan", data_use="unknown", runner_id="example-runner",
                     model="example-model-medium", effort="high", zone="public", text_chars=1234, policy="primary", use_case="code-review")


class BatchGoTests(unittest.TestCase):
    def test_one_go_covers_a_list_of_calls_each_shown_first(self):
        from dataclasses import replace
        first = replace(go_request(), use_case="readiness-check", source="trial text ready", text_chars=33)
        second = replace(first, model="example-other-high", source="trial text switch-test", text_chars=250)
        out = FakeTty()
        self.assertTrue(TerminalGo(FakeTty("go\n"), out).ask_many([first, second]))
        text = out.getvalue()
        for fragment in ("2 calls", "example-vendor", "example-model-medium", "example-other-high", "trial text switch-test", "250"):
            self.assertIn(fragment, text)
        self.assertEqual(text.count("Type go"), 1)

    def test_anything_but_go_cancels_the_whole_list(self):
        self.assertFalse(TerminalGo(FakeTty("yes\n"), FakeTty()).ask_many([go_request()]))

    def test_one_go_never_covers_two_destinations(self):
        from dataclasses import replace
        for change in ({"vendor": "other-vendor"}, {"plan": "other-plan"}, {"data_use": "trains"}, {"runner_id": "other-runner"},
                       {"policy": "fallback"}):
            out = FakeTty()
            with self.assertRaises(Refusal) as caught:
                TerminalGo(FakeTty("go\n"), out).ask_many([go_request(), replace(go_request(), **change)])
            self.assertIs(caught.exception.code, RefusalCode.BAD_POLICY, change)
            self.assertNotIn("Type go", out.getvalue(), "refused before anything is shown")

    def test_a_list_also_needs_a_terminal(self):
        with self.assertRaises(Refusal):
            TerminalGo(FakeTty("go\n", tty=False), FakeTty()).ask_many([go_request()])


class TerminalGoTests(unittest.TestCase):
    def ask(self, typed, stdin_tty=True, out_tty=True):
        out = FakeTty(tty=out_tty)
        answer = TerminalGo(FakeTty(typed, tty=stdin_tty), out).ask(go_request())
        return answer, out.getvalue()

    def test_typing_go_is_a_go(self):
        self.assertTrue(self.ask("go\n")[0])
        self.assertTrue(self.ask("  go  \n")[0])

    def test_anything_else_is_not_a_go(self):
        for typed in ("", "\n", "GO\n", "Go\n", "y\n", "yes\n", "go ahead\n", "no\n", "go!\n"):
            self.assertFalse(self.ask(typed)[0], repr(typed))

    def test_the_user_is_shown_destination_zone_size_policy_and_model(self):
        _, shown = self.ask("no\n")
        for fragment in ("example-vendor", "example-plan", "public", "1234", "primary", "example-model-medium", "go"):
            self.assertIn(fragment, shown)

    def test_without_a_terminal_it_refuses_rather_than_assuming_a_go(self):
        for stdin_tty, out_tty in ((False, True), (True, False), (False, False)):
            with self.assertRaises(Refusal) as caught:
                self.ask("go\n", stdin_tty=stdin_tty, out_tty=out_tty)
            self.assertIs(caught.exception.code, RefusalCode.NOT_ATTENDED)


class ChildEnvTests(unittest.TestCase):
    def test_only_the_allowlist_gets_through(self):
        parent = {"PATH": "/bin", "HOME": "/home/example", "LANG": "en_GB.UTF-8", "TERM": "xterm", "EXTRA_NEEDED": "1", "OTHER": "2"}
        child = build_child_env(parent, extra_allowed=("EXTRA_NEEDED",))
        self.assertEqual(child, {"PATH": "/bin", "HOME": "/home/example", "LANG": "en_GB.UTF-8", "TERM": "xterm", "EXTRA_NEEDED": "1"})

    def test_canary_secrets_never_reach_the_child(self):
        canaries = {
            "AWS_SECRET_ACCESS_KEY": "canary-aws", "AWS_ACCESS_KEY_ID": "canary", "GITHUB_TOKEN": "canary",
            "ANTHROPIC_API_KEY": "canary", "OPENAI_API_KEY": "canary", "GOOGLE_API_KEY": "canary", "GEMINI_API_KEY": "canary",
            "SSH_AUTH_SOCK": "canary", "NPM_TOKEN": "canary",
            "CLAUDE_CODE_OAUTH_TOKEN": "canary", "CODEX_API_KEY": "canary",  # the tools' own credential variables
        }
        child = build_child_env({"PATH": "/bin", "HOME": "/home/example", **canaries}, extra_allowed=())
        for name in canaries:
            self.assertNotIn(name, child)
        self.assertNotIn("canary", " ".join(child.values()))

    def test_a_credential_cannot_be_added_to_the_allowlist(self):
        for name in ("AWS_SECRET_ACCESS_KEY", "SOME_API_KEY", "MY_TOKEN", "DB_PASSWORD", "X_SECRET", "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_API_KEY"):
            with self.assertRaises(ValueError, msg=name):
                build_child_env({}, extra_allowed=(name,))

    def test_a_missing_variable_is_left_out_not_blank(self):
        self.assertEqual(build_child_env({}, extra_allowed=()), {})

    def test_the_base_list_is_the_one_in_the_adr(self):
        self.assertEqual(set(ALWAYS_ALLOWED), {"PATH", "HOME", "LANG", "TERM"})


if __name__ == "__main__":
    unittest.main()
