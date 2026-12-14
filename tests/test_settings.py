"""The user's settings files: what they may say, and that anything else refuses rather than guessing."""
import json
import pathlib
import tempfile
import unittest

from model_router.adapters.settings import InternalTextSetting, load_internal_text
from model_router.domain.zones import Refusal, RefusalCode


class InternalTextSettingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = pathlib.Path(self._tmp.name) / "internal-text.json"

    def load(self, data):
        self.path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return load_internal_text(self.path)

    def test_no_file_means_no_runner_takes_internal_text(self):
        setting = load_internal_text(self.path)
        self.assertEqual(setting, InternalTextSetting())
        self.assertEqual(setting.runners, frozenset())
        self.assertIsNone(setting.denylist)

    def test_it_names_the_runners_that_may_take_internal_text_and_where_the_deny_list_is(self):
        listed = str(pathlib.Path(self._tmp.name) / "list.txt")
        setting = self.load({"version": 1, "runners": ["example-runner"], "denylist": listed})
        self.assertEqual(setting.runners, frozenset({"example-runner"}))
        self.assertEqual(setting.denylist, pathlib.Path(listed))
        self.assertEqual(self.load({"version": 1, "runners": []}).runners, frozenset())

    def test_anything_else_refuses(self):
        bad = [
            "not json", [], {"runners": ["example-runner"]}, {"version": 2, "runners": []}, {"version": 1},
            {"version": 1, "runners": "example-runner"}, {"version": 1, "runners": [""]}, {"version": 1, "runners": [3]},
            {"version": 1, "runners": [], "denylist": ""}, {"version": 1, "runners": [], "denylist": 5},
            {"version": 1, "runners": [], "denylist": "relative/list.txt"}, {"version": 1, "runners": [], "extra": True},
        ]
        for data in bad:
            with self.assertRaises(Refusal) as caught:
                self.load(data)
            self.assertIs(caught.exception.code, RefusalCode.CONFIG_INVALID, data)

    def test_a_file_that_cannot_be_read_refuses(self):
        self.path.mkdir()
        with self.assertRaises(Refusal) as caught:
            load_internal_text(self.path)
        self.assertIs(caught.exception.code, RefusalCode.CONFIG_INVALID)


if __name__ == "__main__":
    unittest.main()
