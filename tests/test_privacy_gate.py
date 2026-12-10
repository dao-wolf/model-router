"""Tests for scripts/privacy_gate.py.

Strings the gate would flag are built from pieces, so this file does not trip the gate itself.
"""
import contextlib
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "privacy_gate.py"
AT = "@"
USERS = "/Users/"


def load_gate():
    spec = importlib.util.spec_from_file_location("privacy_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gate = load_gate()


def run_gate(*argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = gate.main(argv)
    return code, out.getvalue(), err.getvalue()


class GenericChecks(unittest.TestCase):
    def test_a_personal_email_is_flagged(self):
        self.assertIn("email", gate.generic_labels("write to jo" + AT + "gmail.com"))

    def test_made_up_and_noreply_emails_pass(self):
        for line in ("a" + AT + "example.com", "12+x" + AT + "users.noreply.github.com", "noreply" + AT + "anthropic.com"):
            self.assertEqual(gate.generic_labels(line), [], line)

    def test_a_real_home_path_is_flagged(self):
        self.assertIn("home-path", gate.generic_labels("see " + USERS + "jane/notes"))

    def test_a_made_up_home_path_passes(self):
        self.assertEqual(gate.generic_labels("see " + USERS + "alice/notes"), [])

    def test_an_aws_key_id_is_flagged(self):
        self.assertIn("secret:aws-access-key-id", gate.generic_labels("k=" + "AKIA" + "A" * 16))


class DenyListTerms(unittest.TestCase):
    def test_a_word_term_matches_whole_words_only(self):
        terms = gate.parse_terms("Sam\n")
        self.assertEqual([h.line for h in gate.scan_text("f", "x\nSam said", terms, generic=False)], [2])
        self.assertEqual(gate.scan_text("f", "a sample", terms, generic=False), [])

    def test_a_hit_names_the_term_by_number_never_by_text(self):
        terms = gate.parse_terms("# comment\nSecretWord\n")
        (hit,) = gate.scan_text("f", "has secretword", terms, generic=False)
        self.assertEqual(str(hit), "f:1 term#2")


class CommandLine(unittest.TestCase):
    def folder(self, **files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            (pathlib.Path(tmp.name) / name).write_text(text, encoding="utf-8")
        return tmp.name

    def test_a_clean_folder_exits_0(self):
        code, _, err = run_gate("--generic-only", "--root", self.folder(a="hello"))
        self.assertEqual(code, 0)
        self.assertIn("0 hits", err)

    def test_a_hit_exits_1_without_printing_the_match(self):
        code, out, _ = run_gate("--generic-only", "--root", self.folder(a="x " + USERS + "jane/y"))
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "a:1 home-path")

    def test_the_deny_list_comes_from_the_environment(self):
        root = self.folder(a="the word Zebra here")
        deny = pathlib.Path(self.folder(d="Zebra\n")) / "d"
        code, out, _ = run_gate("--root", root, env={"MR_PRIVACY_DENYLIST": str(deny)})
        self.assertEqual((code, out.strip()), (1, "a:1 term#1"))

    def test_a_required_deny_list_that_is_missing_exits_2(self):
        code, _, err = run_gate("--require-denylist", "--denylist", "/nonexistent/none.txt", "--root", self.folder(a="x"))
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_this_repo_has_no_generic_hits(self):
        code, out, _ = run_gate("--generic-only", "--root", str(ROOT))
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
