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
