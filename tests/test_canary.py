"""The test canary: the tests run with HOME in a temporary folder, and the run fails if the router's real usage log or
readiness record changed (size or modification time) while the tests ran."""
import os
import pathlib
import pwd
import tempfile
import subprocess
import sys
import unittest

from tests import canary

REAL_HOME = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)


class CanaryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name)

    def test_it_watches_the_real_usage_log_readiness_record_zone_map_and_internal_text_setting(self):
        watched = [path.relative_to(REAL_HOME).as_posix() for path in canary.REAL_STATE_FILES]
        self.assertEqual(watched, [".local/state/model-router/usage.jsonl", ".local/state/model-router/readiness.json",
                                   ".config/model-router/zone-map.json", ".config/model-router/internal-text.json"])

    def test_a_file_that_grows_is_reported(self):
        path = self.base / "usage.jsonl"
        path.write_text("one line\n")
        before = canary.readings([path])
        with open(path, "a") as handle:
            handle.write("another line\n")
        self.assertEqual(canary.changed(before, canary.readings([path])), [str(path)])

    def test_a_file_that_appears_or_goes_away_is_reported(self):
        path = self.base / "readiness.json"
        before = canary.readings([path])
        path.write_text("{}")
        self.assertEqual(canary.changed(before, canary.readings([path])), [str(path)])
        after = canary.readings([path])
        path.unlink()
        self.assertEqual(canary.changed(after, canary.readings([path])), [str(path)])

    def test_files_that_did_not_change_are_not_reported(self):
        path = self.base / "usage.jsonl"
        path.write_text("same\n")
        missing = self.base / "never-there.json"
        self.assertEqual(canary.changed(canary.readings([path, missing]), canary.readings([path, missing])), [])

    def test_a_rewrite_of_the_same_size_with_a_different_modification_time_is_reported(self):
        path = self.base / "readiness.json"
        path.write_text('{"a": 1}')
        os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
        before = canary.readings([path])
        path.write_text('{"a": 2}')
        self.assertEqual(path.stat().st_size, len('{"a": 1}'))
        os.utime(path, ns=(1_000_000_000_000_000_001, 1_000_000_000_000_000_001))
        self.assertEqual(canary.changed(before, canary.readings([path])), [str(path)])

    def test_the_alarm_names_the_count_and_paths_and_both_possible_causes(self):
        message = canary.alarm_message(["/real/usage.jsonl", "/real/readiness.json"])
        self.assertIn("CANARY: 2 real router state file(s) changed during the tests (size or modification time)", message)
        self.assertIn("/real/usage.jsonl, /real/readiness.json", message)
        self.assertIn("If you ran the router meanwhile, re-run the tests.", message)
        self.assertIn("Otherwise a test reached the real files: find it before trusting this run.", message)

    def test_no_router_setting_from_the_callers_environment_reaches_the_tests(self):
        """The set-up runs once on import, so it is imported afresh in a process whose environment has the settings."""
        settings = ("MR_CONFIG_DIR", "MR_STATE_DIR", "MR_ZONE_MAP", "MR_AGY_SCRATCH", "MR_AGY", "MR_PRIVACY_DENYLIST")
        environ = {**os.environ, **dict.fromkeys(settings, "/nonexistent/made-up")}
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import os, tests; "
                "print(sorted(name for name in os.environ if name.startswith('MR_')))")
        root = pathlib.Path(__file__).resolve().parent.parent
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(root)], env=environ, capture_output=True,
                              text=True, check=True)
        self.assertEqual(done.stdout.strip(), "[]")

    def test_home_is_a_temporary_folder_while_the_tests_run(self):
        self.assertNotEqual(pathlib.Path(os.environ["HOME"]).resolve(), REAL_HOME.resolve())
        self.assertNotEqual(pathlib.Path.home().resolve(), REAL_HOME.resolve())
        self.assertTrue(pathlib.Path(os.environ["HOME"]).is_dir())


if __name__ == "__main__":
    unittest.main()
