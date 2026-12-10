"""The made-up zone map used by tests. The real map is passed in by configuration and never lives in this repo."""
import json
import pathlib
import unittest

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "zone-map.example.json"
ZONES = {"public", "internal", "restricted"}


class ZoneMapFixtureTests(unittest.TestCase):
    def setUp(self):
        self.zone_map = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_it_has_a_known_version(self):
        self.assertEqual(self.zone_map["version"], 1)

    def test_every_folder_maps_to_a_known_zone(self):
        self.assertTrue(self.zone_map["folders"])
        self.assertLessEqual(set(self.zone_map["folders"].values()), ZONES)

    def test_every_zone_is_shown_at_least_once(self):
        self.assertEqual(set(self.zone_map["folders"].values()), ZONES)

    def test_every_folder_is_visibly_made_up(self):
        names = list(self.zone_map["folders"]) + self.zone_map["excluded_folders"] + self.zone_map["held_back_names"]
        self.assertTrue(all(name.startswith("example-") for name in names), names)

    def test_an_excluded_folder_is_not_also_mapped(self):
        self.assertFalse(set(self.zone_map["excluded_folders"]) & set(self.zone_map["folders"]))


if __name__ == "__main__":
    unittest.main()
