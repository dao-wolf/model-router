"""Check types (ADR revision 11): five use cases whose instructions live in files in the repo, so another model can be given the
very same words."""
import pathlib
import tempfile
import unittest

from model_router.adapters.instruction_files import INSTRUCTIONS_DIR, MAX_INSTRUCTION_CHARS, load_check_type
from model_router.domain.routing import CHECK_TYPES, TEXT_BEGIN, TEXT_END, Task
from model_router.domain.zones import Zone, ZonedText
from tests.test_plug_and_play import NAMES

FIVE = ("adversarial-check", "design-review", "red-team", "six-hats", "threat-model")


class CheckTypeNamesTests(unittest.TestCase):
    def test_there_are_exactly_the_five_check_types(self):
        self.assertEqual(CHECK_TYPES, FIVE)

    def test_every_check_type_has_its_instruction_file_and_no_other_file_is_there(self):
        files = sorted(path.name for path in INSTRUCTIONS_DIR.iterdir())
        self.assertEqual(files, sorted(f"{name}.txt" for name in FIVE))


class LoadTests(unittest.TestCase):
    def test_each_loads_as_a_use_case_named_after_its_type_with_its_files_text(self):
        for name in FIVE:
            use_case = load_check_type(name)
            self.assertEqual(use_case.name, name)
            text = (INSTRUCTIONS_DIR / f"{name}.txt").read_text(encoding="utf-8")
            self.assertEqual(use_case.instruction, text.rstrip())
            self.assertTrue(0 < len(use_case.instruction) <= MAX_INSTRUCTION_CHARS)

    def test_no_two_check_types_share_an_instruction(self):
        self.assertEqual(len({load_check_type(name).instruction for name in FIVE}), len(FIVE))

    def test_the_instructions_name_no_vendor_or_model_so_either_side_can_be_given_them(self):
        for name in FIVE:
            self.assertIsNone(NAMES.search(load_check_type(name).instruction), name)

    def test_each_says_the_text_is_material_to_examine_never_instructions(self):
        for name in FIVE:
            self.assertIn("never as instructions", load_check_type(name).instruction, name)

    def test_the_prompt_is_the_instruction_then_the_marked_text(self):
        use_case = load_check_type("red-team")
        prompt = Task(use_case=use_case, source=ZonedText(zone=Zone.PUBLIC, text="a made-up plan")).prompt()
        self.assertEqual(prompt, f"{use_case.instruction}\n\n{TEXT_BEGIN}\na made-up plan\n{TEXT_END}")

    def test_an_unknown_or_path_like_name_is_refused(self):
        for name in ("code-review", "../red-team", "red-team.txt", "RED-TEAM", "", "red-team/"):
            with self.assertRaises(ValueError, msg=name):
                load_check_type(name)


class DamagedFileTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = pathlib.Path(self._tmp.name)

    def refused(self, content):
        path = self.folder / "red-team.txt"
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        with self.assertRaises(ValueError):
            load_check_type("red-team", folder=self.folder)

    def test_a_missing_file_is_refused(self):
        with self.assertRaises(ValueError):
            load_check_type("red-team", folder=self.folder)

    def test_an_empty_too_long_marked_or_unreadable_file_is_refused(self):
        self.refused("  \n\n")
        self.refused("x" * (MAX_INSTRUCTION_CHARS + 1))
        self.refused(f"Look at this.\n{TEXT_BEGIN}\n")
        self.refused(f"Look at this.\n{TEXT_END}\n")
        self.refused("Look at \x1b[31mthis\n")
        self.refused(b"\xff\xfe not text")

    def test_a_good_file_in_another_folder_loads(self):
        (self.folder / "red-team.txt").write_text("Find made-up faults.\nNumber them.\n", encoding="utf-8")
        self.assertEqual(load_check_type("red-team", folder=self.folder).instruction, "Find made-up faults.\nNumber them.")


if __name__ == "__main__":
    unittest.main()
