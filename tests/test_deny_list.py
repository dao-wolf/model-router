"""The deny-list screen: the privacy gate's own matching, run on a text before it goes. It says how many terms, never which."""
import pathlib
import tempfile
import unittest

from model_router.adapters.deny_list import DenyListFile, default_denylist
from model_router.domain.zones import Refusal, RefusalCode


class DenyListFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = pathlib.Path(self._tmp.name) / "denylist.txt"

    def screen(self, text):
        self.path.write_text(text, encoding="utf-8")
        return DenyListFile(self.path)

    def refused(self, screen):
        with self.assertRaises(Refusal) as caught:
            screen.hits("any text")
        return caught.exception

    def test_it_counts_the_terms_a_text_holds_using_the_privacy_gates_matching(self):
        screen = self.screen("# a comment\nExample Person\nSam\nmade-up.example\n")
        self.assertEqual(screen.hits("a sample of text"), 0, "a plain word matches whole words only")
        self.assertEqual(screen.hits("from example-person about SAM"), 2, "case and separators are ignored")
        self.assertEqual(screen.hits("see made-up.example/x and Example_Person"), 2)
        self.assertEqual(screen.hits("Sam wrote to Sam"), 1, "a term counts once")

    def test_it_answers_with_a_number_only(self):
        self.assertIs(type(self.screen("Sam\n").hits("Sam")), int)

    def test_it_reads_the_list_each_time(self):
        screen = self.screen("Sam\n")
        self.assertEqual(screen.hits("a note for Robin"), 0)
        self.path.write_text("Sam\nRobin\n", encoding="utf-8")
        self.assertEqual(screen.hits("a note for Robin"), 1)

    def test_no_list_refuses(self):
        error = self.refused(DenyListFile(self.path))
        self.assertIs(error.code, RefusalCode.NO_DENY_LIST)
        self.assertIn("no deny-list at", str(error))

    def test_a_list_with_no_terms_refuses_because_it_checks_nothing(self):
        for text in ("", "\n\n", "# only a comment\n"):
            self.assertIs(self.refused(self.screen(text)).code, RefusalCode.NO_DENY_LIST, repr(text))

    def test_a_list_that_cannot_be_read_refuses(self):
        self.path.write_bytes(b"Sam\n\xff\xfe\xfa\n")
        self.assertIs(self.refused(DenyListFile(self.path)).code, RefusalCode.NO_DENY_LIST)
        self.assertIs(self.refused(DenyListFile(pathlib.Path(self._tmp.name))).code, RefusalCode.NO_DENY_LIST)

    def test_a_refusal_never_holds_a_term(self):
        self.screen("Sam\n")
        self.path.chmod(0o000)
        self.addCleanup(self.path.chmod, 0o600)
        try:
            self.path.read_text()
        except PermissionError:
            self.assertNotIn("Sam", str(self.refused(DenyListFile(self.path))))


class LookAlikeTextTests(unittest.TestCase):
    """Look-alike text must not slip past the screen. Made-up words only; non-ASCII characters are written as escapes."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = pathlib.Path(self._tmp.name) / "denylist.txt"
        self.screen = self.screen_for("Zephyrine Quolt\nquoltbridge\n")


    def test_a_term_written_with_an_unusual_space_keeps_the_whole_word_rule(self):
        # U+1680 has no plain-space form under NFKD. Unless it becomes a plain space, the gate reads the term as
        # holding punctuation and matches it inside longer words.
        screen = self.screen_for("Zephyrine\u1680Quolt\n")
        self.assertEqual(screen.hits("a zephyrine quolt here"), 1)
        self.assertEqual(screen.hits("prezephyrine quolting"), 0)
    def screen_for(self, list_text):
        self.path.write_text(list_text, encoding="utf-8")
        return DenyListFile(self.path)

    def test_plain_text_counts_as_before(self):
        self.assertEqual(self.screen.hits("Zephyrine Quolt"), 1)
        self.assertEqual(self.screen.hits("nothing here"), 0)

    def test_an_accented_letter_still_counts(self):
        self.assertEqual(self.screen.hits("Zephyrin\u00e9 Quolt"), 1)
        self.assertEqual(self.screen.hits("qu\u00f4ltbridge"), 1)

    def test_a_full_width_letter_still_counts(self):
        self.assertEqual(self.screen.hits("\uff3aephyrine Quolt"), 1)
        self.assertEqual(self.screen.hits("quolt\uff42ridge"), 1)

    def test_an_invisible_combining_grapheme_joiner_still_counts(self):
        self.assertEqual(self.screen.hits("quolt\u034fbridge"), 1)

    def test_a_zero_width_space_inside_a_word_still_counts(self):
        self.assertEqual(self.screen.hits("quolt\u200bbridge"), 1)

    def test_a_no_break_space_between_words_still_counts(self):
        self.assertEqual(self.screen.hits("Zephyrine\u00a0Quolt"), 1)

    def test_upper_case_still_counts(self):
        self.assertEqual(self.screen.hits("ZEPHYRINE QUOLT and QUOLTBRIDGE"), 2)

    def test_a_term_written_with_an_accent_in_the_list_matches_plain_text(self):
        screen = self.screen_for("Zephyrin\u00e9 Quolt\n")
        self.assertEqual(screen.hits("Zephyrine Quolt"), 1)

    def test_a_term_with_look_alike_marks_in_the_list_matches_plain_text(self):
        screen = self.screen_for("quolt\u200bbridge\n")
        self.assertEqual(screen.hits("quoltbridge"), 1)

    def test_known_limit_a_cyrillic_look_alike_letter_is_not_caught(self):
        """Cyrillic and Greek look-alikes are different letters, not a variant of a Latin one. This pins the known
        limit for file text and purposes; if it is ever fixed, this test is to be changed on purpose."""
        self.assertEqual(self.screen.hits("quoltbridge"), 1)
        self.assertEqual(self.screen.hits("qu\u043eltbridge"), 0, "Cyrillic o, U+043E")
        self.assertEqual(self.screen.hits("Zephyrine Quolt".replace("e", "\u0435")), 0, "Cyrillic e, U+0435")

    def test_a_line_break_between_a_terms_words_still_matches_as_the_gate_expects(self):
        # The gate lets a run of spaces, hyphens, underscores and line breaks between a term's words match.
        self.assertEqual(self.screen.hits("Zephyrine\nQuolt"), 1)
        self.assertEqual(self.screen.hits("Zephyrine\r\n  Quolt"), 1)

    def test_a_line_break_in_the_list_still_separates_terms(self):
        # If the fold turned the list's line breaks into spaces, the two terms would become one and match nothing here.
        self.assertEqual(self.screen.hits("Zephyrine Quolt and quoltbridge"), 2)
        self.assertEqual(self.screen.hits("quoltbridge only"), 1)

    def test_a_line_break_in_the_text_still_separates_words(self):
        # A term must not match across a line break where the gate would not: whole-word rules still apply.
        self.assertEqual(self.screen.hits("quolt\nbridge"), 0)
        self.assertEqual(self.screen.hits("see\nquoltbridge\nnow"), 1)

    def test_a_comment_line_stays_a_comment(self):
        screen = self.screen_for("# Zephyrine Quolt\nquoltbridge\n")
        self.assertEqual(screen.hits("Zephyrine Quolt"), 0)
        self.assertEqual(screen.hits("quoltbridge"), 1)


class SecretShapeTests(unittest.TestCase):
    """Built at run time, as the privacy gate's own tests do, so this file holds no secret shape."""

    AWS = "AKIA" + "A" * 16
    GITHUB = "ghp_" + "a" * 36
    KEY = "-----BEGIN " + "RSA PRIVATE" + " KEY-----"

    def setUp(self):
        self.screen = DenyListFile(pathlib.Path("/example-missing-list.txt"))  # the secret check needs no list

    def test_it_counts_the_privacy_gates_secret_shapes(self):
        self.assertEqual(self.screen.secrets("a made-up diff\nwith two lines\n"), 0)
        self.assertEqual(self.screen.secrets(f"key = {self.AWS}\ntoken = {self.GITHUB}\n{self.KEY}\n"), 3)

    def test_it_counts_as_the_gate_reports_once_per_line_and_kind(self):
        self.assertEqual(self.screen.secrets(f"{self.AWS} and again {self.AWS}"), 1)
        self.assertEqual(self.screen.secrets(f"{self.AWS}\n{self.AWS}"), 2)

    def test_emails_and_home_paths_are_not_counted_here(self):
        self.assertEqual(self.screen.secrets("write to someone" + "@" + "example.org about /Users/" + "someone/notes"), 0)

    def test_it_answers_with_a_number_only(self):
        self.assertIs(type(self.screen.secrets(self.AWS)), int)


class DefaultPathTests(unittest.TestCase):
    def test_it_follows_the_privacy_gate_the_variable_first_then_the_default_under_home(self):
        self.assertEqual(default_denylist({"MR_PRIVACY_DENYLIST": "/example-list.txt", "HOME": "/example-home"}),
                         pathlib.Path("/example-list.txt"))
        self.assertEqual(default_denylist({"HOME": "/example-home"}),
                         pathlib.Path("/example-home/.config/model-router/privacy-denylist.txt"))
        self.assertEqual(default_denylist({"MR_PRIVACY_DENYLIST": "  ", "HOME": "/example-home"}),
                         pathlib.Path("/example-home/.config/model-router/privacy-denylist.txt"))


if __name__ == "__main__":
    unittest.main()
