"""The Gemini adapter around a fake `agy` program: arguments, folder, environment, hook files and failure mapping."""
import json
import os
import pathlib
import stat
import sys
import tempfile
import time
import unittest

from model_router.adapters.agy_cli import AgyCli, CARBON, HYDROGEN, NEON, RUNNER_ID, parse_variant, variant_name
from model_router.domain.models import Effort, ModelFailure, ModelId, ToolsOffGuarantee
from model_router.domain.outcome import Outcome
from model_router.domain.permit import permit
from model_router.domain.routing import CODE_REVIEW, Assignment, Task, UseCase
from model_router.domain.zones import Refusal, Zone, ZonedText
from tests import agy_fixtures as fx
from tests.fake_agy import FAKE_AGY as FAKE

REPO = pathlib.Path(__file__).resolve().parent.parent

VARIANT = "gemini-4-hydrogen-medium"  # what the tool calls Hydrogen at medium effort
CANARIES = {"AWS_SECRET_ACCESS_KEY": "canary", "GITHUB_TOKEN": "canary", "ANTHROPIC_API_KEY": "canary", "OPENAI_API_KEY": "canary", "GEMINI_API_KEY": "canary", "CLAUDE_CODE_OAUTH_TOKEN": "canary", "CODEX_API_KEY": "canary"}


class AdapterCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.fake = self.bin / "agy"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o755)
        self.scratch = self.dir / "scratch"
        self.behave()

    def behave(self, **spec):
        spec.setdefault("stdout", fx.good_stream(model=VARIANT))
        (self.bin / "behaviour.json").write_text(json.dumps(spec))

    def adapter(self, **kwargs):
        environ = {**os.environ, **CANARIES}
        return AgyCli(binary=str(self.fake), scratch=self.scratch, environ=environ, **kwargs)

    def permitted(self, text="a made-up diff", model=HYDROGEN, effort=Effort.MEDIUM):
        task = Task(use_case=CODE_REVIEW, source=ZonedText(Zone.PUBLIC, text))
        adapter = self.adapter()
        return permit(Assignment(task, model, effort), adapter.destination)

    def last_call(self):
        return json.loads((self.bin / "last-call.json").read_text())


class PortShapeTests(AdapterCase):
    def test_it_takes_no_internal_text_unless_the_users_setting_says_so(self):
        self.assertFalse(self.adapter().destination.allows_internal)
        self.assertFalse(AgyCli.destination.allows_internal)
        on = self.adapter(allows_internal=True).destination
        self.assertTrue(on.allows_internal)
        self.assertEqual((on.vendor, on.plan, on.data_use), (AgyCli.destination.vendor, AgyCli.destination.plan, AgyCli.destination.data_use))
        self.assertFalse(self.adapter().destination.allows_internal, "one adapter's setting does not leak into another")

    def test_it_describes_what_it_can_do_honestly(self):
        adapter = self.adapter()
        self.assertEqual(adapter.capabilities.runner_id, RUNNER_ID)
        self.assertIn(HYDROGEN, adapter.capabilities.models)
        self.assertIs(adapter.capabilities.tools_off, ToolsOffGuarantee.DENIED_AND_VOIDED)
        self.assertIn("1.5.25", adapter.capabilities.tested_versions)
        self.assertFalse(adapter.destination.allows_internal)

    def test_it_offers_three_gemini_models_each_with_the_levels_agy_listed_on_13_december_2026(self):
        low_to_high = {Effort.LOW, Effort.MEDIUM, Effort.HIGH}
        self.assertEqual(
            dict(self.adapter().capabilities.models),
            {NEON: low_to_high | {Effort.XHIGH}, CARBON: low_to_high, HYDROGEN: low_to_high | {Effort.XHIGH}},
        )

    def test_the_installed_version_is_read_without_a_model_call(self):
        self.assertEqual(self.adapter().installed_version(), "1.5.25")
        self.behave(version_out="agy version 2.0.1\n")
        self.assertEqual(self.adapter().installed_version(), "2.0.1")
        self.assertFalse((self.bin / "last-call.json").exists())

    def test_the_version_tried_live_on_13_december_2026_is_tested(self):
        self.behave(version_out="1.5.30\n")
        adapter = self.adapter()
        self.assertIn(adapter.installed_version(), adapter.capabilities.tested_versions)

    def test_a_missing_or_broken_binary_has_no_version(self):
        missing = AgyCli(binary=str(self.dir / "nope"), scratch=self.scratch, environ=dict(os.environ))
        self.assertIsNone(missing.installed_version())
        self.behave(version_exit=1)
        self.assertIsNone(self.adapter().installed_version())
        self.behave(version_out="no digits here")
        self.assertIsNone(self.adapter().installed_version())

    def test_a_scratch_folder_inside_the_repository_is_refused(self):
        with self.assertRaises(Refusal):
            AgyCli(binary=str(self.fake), scratch=REPO / "scratch", environ={})


class VariantNameTests(unittest.TestCase):
    def test_a_name_from_the_tools_list_is_a_model_and_an_effort(self):
        self.assertEqual(parse_variant("gemini-4-neon-xhigh"), (NEON, Effort.XHIGH))
        self.assertEqual(variant_name(CARBON, Effort.HIGH), "gemini-4-carbon-high")

    def test_a_name_the_adapter_does_not_offer_is_refused_with_the_offered_names(self):
        for name in ("gemini-4-carbon-xhigh", "gemini-4-neon", "claude-opus-5-5-high", "gemini-4-hydrogen-max"):
            with self.assertRaises(ValueError) as caught:
                parse_variant(name)
            self.assertIn("gemini-4-carbon-high", str(caught.exception))


class PrepareTests(AdapterCase):
    def test_it_writes_the_deny_all_hook_in_the_scratch_folder_and_makes_a_git_repo(self):
        self.adapter().prepare()
        hooks = json.loads((self.scratch / ".agents" / "hooks.json").read_text())
        (entry,) = hooks.values()
        (matcher,) = entry["PreToolUse"]
        self.assertEqual(matcher["matcher"], "*")
        command = matcher["hooks"][0]["command"]
        self.assertTrue(command.endswith(".agents/deny.sh"))
        self.assertTrue(os.access(command, os.X_OK))
        self.assertIn('"decision":"deny"', (self.scratch / ".agents" / "deny.sh").read_text())
        self.assertTrue((self.scratch / ".git").exists())

    def test_the_scratch_folder_is_private(self):
        self.adapter().prepare()
        self.assertEqual(stat.S_IMODE(self.scratch.stat().st_mode), 0o700)

    def test_it_is_safe_to_repeat_and_repairs_a_tampered_hook(self):
        adapter = self.adapter()
        adapter.prepare()
        deny = self.scratch / ".agents" / "deny.sh"
        original = deny.read_text()
        deny.write_text("#!/bin/sh\nprintf '{\"decision\":\"allow\"}\\n'\n")
        adapter.prepare()
        adapter.prepare()
        self.assertEqual(deny.read_text(), original)
        self.assertTrue(os.access(deny, os.X_OK))


class RunTests(AdapterCase):
    def test_a_valid_run_gives_a_reply_with_the_zone_usage_and_proof(self):
        reply = self.adapter().run(self.permitted())
        self.assertEqual(reply.text, "1. line 3: a made-up defect\n")
        self.assertIs(reply.zone, Zone.PUBLIC)
        self.assertEqual(reply.model, HYDROGEN)
        self.assertEqual(reply.usage.total_tokens, 2025)
        self.assertIn("hook", reply.tools_off_proof)

    def test_the_command_line_is_fixed_and_safe(self):
        self.adapter().run(self.permitted("THE-TEXT"))
        call = self.last_call()
        argv = call["argv"]
        self.assertEqual(argv[0], "-p")
        self.assertIn("THE-TEXT", argv[1])
        rest = argv[2:]
        self.assertEqual(rest[rest.index("--model") + 1], VARIANT)
        self.assertEqual(rest[rest.index("--effort") + 1], "medium")
        self.assertEqual(rest[rest.index("--mode") + 1], "accept-edits")
        self.assertEqual(rest[rest.index("--output-format") + 1], "stream-json")
        for flag in ("--sandbox", "--disable-slash-commands", "--print-timeout"):
            self.assertIn(flag, rest)
        self.assertNotIn("--dangerously-skip-permissions", argv)

    def test_it_runs_in_the_scratch_folder_with_stdin_closed(self):
        self.adapter().run(self.permitted())
        call = self.last_call()
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.scratch))
        self.assertEqual(call["stdin"], "")

    def test_canary_secrets_in_the_parent_environment_never_reach_the_child(self):
        self.adapter().run(self.permitted())
        keys = set(self.last_call()["env_keys"])
        for name in CANARIES:
            self.assertNotIn(name, keys)
        # macOS may add its own variables to any process; what matters is that nothing outside the allowlist came from us
        allowed = {"PATH", "HOME", "LANG", "TERM", "TMPDIR", "LC_ALL", "USER", "LOGNAME", "AGY_CLI_DISABLE_AUTO_UPDATE"}
        self.assertLessEqual(keys - {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"}, allowed)

    def test_the_tool_is_told_not_to_update_itself_on_every_call_whatever_the_parent_says(self):
        environ = {**os.environ, "AGY_CLI_DISABLE_AUTO_UPDATE": "false"}
        adapter = AgyCli(binary=str(self.fake), scratch=self.scratch, environ=environ)
        adapter.installed_version()
        self.assertEqual((self.bin / "version-updater").read_text(), "true")
        adapter.run(self.permitted())
        self.assertEqual(self.last_call()["updater"], "true")

    def test_the_chosen_model_and_effort_reach_the_tool_and_its_variant_is_what_is_expected_back(self):
        self.behave(stdout=fx.good_stream(model="gemini-4-neon-xhigh"))
        reply = self.adapter().run(self.permitted(model=NEON, effort=Effort.XHIGH))
        argv = self.last_call()["argv"]
        self.assertEqual((argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]), ("gemini-4-neon-xhigh", "xhigh"))
        self.assertEqual(reply.model, NEON)

    def test_a_reply_from_another_effort_level_than_the_one_asked_for_is_void(self):
        self.behave(stdout=fx.good_stream(model="gemini-4-neon-high"))
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted(model=NEON, effort=Effort.XHIGH))
        self.assertIs(caught.exception.outcome, Outcome.VOID)

    def test_a_prompt_that_could_pass_as_a_flag_is_refused(self):
        task = Task(use_case=UseCase("flaggy", "--model other"), source=ZonedText(Zone.PUBLIC, "x"))
        adapter = self.adapter()
        with self.assertRaises(ValueError):
            adapter.run(permit(Assignment(task, HYDROGEN), adapter.destination))
        self.assertFalse((self.bin / "last-call.json").exists())

    def test_a_model_the_adapter_does_not_offer_is_never_run(self):
        with self.assertRaises(ValueError):
            self.adapter().run(self.permitted(model=ModelId("example-other-high")))

    def test_denied_tool_attempts_are_counted_when_the_hook_logged_them(self):
        rows = [fx.init(model=VARIANT), fx.step(0, "DONE", "user_input"), *fx.tool_steps(2, "search_web", {"query": "q"}),
                fx.step(3, "ACTIVE", "agent_response", text_delta="ok"), fx.result("ok")]
        self.behave(stdout=fx.stream(rows), hook_lines=[fx.hook_line(2, "search_web")])
        reply = self.adapter().run(self.permitted())
        self.assertEqual(reply.denied_tool_attempts, 1)

    def test_only_this_runs_hook_entries_are_read(self):
        adapter = self.adapter()
        adapter.prepare()
        (self.scratch / ".agents" / "hook.log").write_text(fx.hook_line(2, "search_web"))  # left from an earlier run
        rows = [fx.init(model=VARIANT), fx.step(0, "DONE", "user_input"), *fx.tool_steps(2, "search_web", {"query": "q"}), fx.result("ok")]
        self.behave(stdout=fx.stream(rows))
        with self.assertRaises(ModelFailure) as caught:
            adapter.run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.VOID)
        self.assertEqual(caught.exception.reason_code, "tool-no-hook-entry")

    def test_a_void_run_raises_a_failure_that_carries_no_text(self):
        rows = [fx.init(model=VARIANT), *fx.tool_steps(2, "read_url_content", {"Url": "u"}, denied=False, output="SECRET-FETCHED"), fx.result("ANSWER-TEXT")]
        self.behave(stdout=fx.stream(rows), hook_lines=[fx.hook_line(2, "read_url_content")])
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.VOID)
        self.assertNotIn("SECRET-FETCHED", str(caught.exception))
        self.assertNotIn("ANSWER-TEXT", str(caught.exception))

    def test_a_quota_message_is_rate_limited(self):
        self.behave(stdout="", stderr="Error: quota exceeded", exit=1)
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.RATE_LIMITED)

    def test_a_login_message_is_login_expired(self):
        self.behave(stdout="", stderr="not signed in", exit=1)
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.LOGIN_EXPIRED)

    def test_a_non_zero_exit_with_no_message_is_void(self):
        self.behave(stdout="", exit=3)
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.VOID)
        self.assertEqual(caught.exception.reason_code, "exit-nonzero")

    def test_a_non_zero_exit_voids_even_a_good_looking_stream(self):
        self.behave(stdout=fx.good_stream(model=VARIANT), exit=2)
        with self.assertRaises(ModelFailure) as caught:
            self.adapter().run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.VOID)

    def test_a_run_that_takes_too_long_is_timed_out_and_its_whole_process_group_is_killed(self):
        self.behave(sleep=30, spawn_child=True)
        started = time.monotonic()
        with self.assertRaises(ModelFailure) as caught:
            self.adapter(process_timeout_seconds=1).run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.TIMED_OUT)
        self.assertLess(time.monotonic() - started, 10)
        pid = self.last_call()["child_pid"]
        time.sleep(0.3)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_a_missing_binary_is_a_void_failure_not_a_crash(self):
        adapter = AgyCli(binary=str(self.dir / "nope"), scratch=self.scratch, environ=dict(os.environ))
        with self.assertRaises(ModelFailure) as caught:
            adapter.run(self.permitted())
        self.assertIs(caught.exception.outcome, Outcome.VOID)
        self.assertEqual(caught.exception.reason_code, "runner-missing")


if __name__ == "__main__":
    unittest.main()
