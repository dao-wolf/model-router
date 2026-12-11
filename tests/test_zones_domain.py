"""Data zones context: the zone map, strictness and front matter. Pure code, no files."""
import json
import pathlib
import unittest

from model_router.domain.zones import (
    Refusal,
    RefusalCode,
    Zone,
    ZoneMap,
    front_matter_zone,
)

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "zone-map.example.json"


def fixture_dict():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def zone_map():
    return ZoneMap.from_dict(fixture_dict())


class ZoneOrderTests(unittest.TestCase):
    def test_restricted_is_stricter_than_internal_is_stricter_than_public(self):
        self.assertIs(Zone.strictest(Zone.PUBLIC, Zone.INTERNAL), Zone.INTERNAL)
        self.assertIs(Zone.strictest(Zone.INTERNAL, Zone.RESTRICTED), Zone.RESTRICTED)
        self.assertIs(Zone.strictest(Zone.PUBLIC, Zone.PUBLIC), Zone.PUBLIC)

    def test_strictest_of_nothing_is_restricted(self):
        self.assertIs(Zone.strictest(), Zone.RESTRICTED)


class ZoneMapValidationTests(unittest.TestCase):
    def assertRefused(self, data, code):
        with self.assertRaises(Refusal) as caught:
            ZoneMap.from_dict(data)
        self.assertIs(caught.exception.code, code)

    def test_the_made_up_fixture_is_accepted(self):
        self.assertIsInstance(zone_map(), ZoneMap)

    def test_an_unknown_version_is_refused(self):
        data = fixture_dict()
        data["version"] = 2
        self.assertRefused(data, RefusalCode.ZONE_MAP_VERSION)

    def test_a_missing_or_non_integer_version_is_refused(self):
        for bad in (None, "1", 1.0, True):
            data = fixture_dict()
            data["version"] = bad
            self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)
        data = fixture_dict()
        del data["version"]
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_it_must_be_an_object(self):
        for bad in ([], "x", None, 3):
            self.assertRefused(bad, RefusalCode.ZONE_MAP_INVALID)

    def test_an_unknown_zone_name_is_refused(self):
        data = fixture_dict()
        data["folders"]["example-notes/shared"] = "open"
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_an_unknown_top_level_key_is_refused(self):
        data = fixture_dict()
        data["allow_everything"] = True
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_folder_names_must_be_relative_and_plain(self):
        for bad in ("/example-notes/shared", "example-notes/../private", "", "example-notes//x", "./x"):
            data = fixture_dict()
            data["folders"][bad] = "public"
            self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_a_folder_cannot_be_both_mapped_and_excluded(self):
        data = fixture_dict()
        data["excluded_folders"].append("example-notes/shared")
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_an_empty_held_back_name_is_refused(self):
        data = fixture_dict()
        data["held_back_names"].append("")
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)

    def test_lists_must_be_lists_of_strings(self):
        data = fixture_dict()
        data["excluded_folders"] = "example-notes/archive"
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)
        data = fixture_dict()
        data["held_back_names"] = [1]
        self.assertRefused(data, RefusalCode.ZONE_MAP_INVALID)


class ZoneForTests(unittest.TestCase):
    def setUp(self):
        self.map = zone_map()

    def zone(self, *parts):
        return self.map.zone_for(parts)

    def refusal(self, *parts):
        with self.assertRaises(Refusal) as caught:
            self.map.zone_for(parts)
        return caught.exception.code

    def test_each_mapped_folder_gives_its_zone(self):
        self.assertIs(self.zone("example-notes", "shared", "a.md"), Zone.PUBLIC)
        self.assertIs(self.zone("example-notes", "team", "a.md"), Zone.INTERNAL)
        self.assertIs(self.zone("example-notes", "private", "a.md"), Zone.RESTRICTED)

    def test_a_subfolder_inherits_the_zone(self):
        self.assertIs(self.zone("example-notes", "shared", "deep", "deeper", "a.md"), Zone.PUBLIC)

    def test_the_longest_matching_folder_wins(self):
        data = fixture_dict()
        data["folders"]["example-notes/shared/sealed"] = "restricted"
        nested = ZoneMap.from_dict(data)
        self.assertIs(nested.zone_for(("example-notes", "shared", "sealed", "a.md")), Zone.RESTRICTED)
        self.assertIs(nested.zone_for(("example-notes", "shared", "open", "a.md")), Zone.PUBLIC)

    def test_an_unmapped_folder_is_refused(self):
        self.assertIs(self.refusal("example-notes", "elsewhere", "a.md"), RefusalCode.UNMAPPED_FOLDER)
        self.assertIs(self.refusal("example-other", "shared", "a.md"), RefusalCode.UNMAPPED_FOLDER)

    def test_a_file_at_the_root_is_refused(self):
        self.assertIs(self.refusal("a.md"), RefusalCode.UNMAPPED_FOLDER)

    def test_a_file_named_like_a_mapped_folder_is_not_inside_it(self):
        self.assertIs(self.refusal("example-notes", "shared"), RefusalCode.UNMAPPED_FOLDER)

    def test_an_excluded_folder_is_refused(self):
        self.assertIs(self.refusal("example-notes", "archive", "a.md"), RefusalCode.EXCLUDED_FOLDER)
        self.assertIs(self.refusal("example-notes", "archive", "deep", "a.md"), RefusalCode.EXCLUDED_FOLDER)

    def test_a_held_back_name_in_the_file_name_is_refused(self):
        self.assertIs(self.refusal("example-notes", "shared", "example-needs-review.md"), RefusalCode.HELD_BACK_NAME)

    def test_a_held_back_name_in_a_folder_name_is_refused(self):
        self.assertIs(self.refusal("example-notes", "shared", "x-example-needs-review-x", "a.md"), RefusalCode.HELD_BACK_NAME)

    def test_a_held_back_name_beats_a_public_folder(self):
        self.assertIs(self.refusal("example-notes", "shared", "EXAMPLE-NEEDS-REVIEW", "a.md"), RefusalCode.HELD_BACK_NAME)

    def test_matching_ignores_case(self):
        self.assertIs(self.zone("Example-Notes", "SHARED", "A.md"), Zone.PUBLIC)
        self.assertIs(self.refusal("EXAMPLE-NOTES", "ARCHIVE", "a.md"), RefusalCode.EXCLUDED_FOLDER)

    def test_matching_ignores_unicode_composition(self):
        data = fixture_dict()
        data["folders"]["example-café"] = "public"  # composed e-acute
        composed = ZoneMap.from_dict(data)
        self.assertIs(composed.zone_for(("example-café", "a.md")), Zone.PUBLIC)  # decomposed

    def test_an_empty_path_is_refused(self):
        self.assertIs(self.refusal(), RefusalCode.UNMAPPED_FOLDER)

    def test_parent_and_current_folder_parts_are_refused(self):
        self.assertIs(self.refusal("example-notes", "shared", "..", "private", "a.md"), RefusalCode.OUTSIDE_ROOT)
        self.assertIs(self.refusal("example-notes", ".", "shared", "a.md"), RefusalCode.OUTSIDE_ROOT)


class FrontMatterTests(unittest.TestCase):
    def test_no_front_matter_says_nothing(self):
        self.assertIsNone(front_matter_zone("# A title\n\nBody\n"))
        self.assertIsNone(front_matter_zone(""))

    def test_a_zone_key_is_read(self):
        self.assertIs(front_matter_zone("---\nzone: restricted\n---\nBody"), Zone.RESTRICTED)
        self.assertIs(front_matter_zone("---\nzone: internal\n---\nBody"), Zone.INTERNAL)
        self.assertIs(front_matter_zone("---\nzone: public\n---\nBody"), Zone.PUBLIC)

    def test_key_and_value_ignore_case_spacing_and_quotes(self):
        self.assertIs(front_matter_zone("---\nZONE :  'Restricted' \n---\n"), Zone.RESTRICTED)
        self.assertIs(front_matter_zone('---\nzone: "public"\n---\n'), Zone.PUBLIC)

    def test_other_keys_are_not_read(self):
        self.assertIsNone(front_matter_zone("---\ntitle: zone: restricted\nzonex: restricted\n---\n"))
        self.assertIsNone(front_matter_zone("---\nnote: restricted\n---\n"))

    def test_a_zone_key_outside_the_front_matter_is_not_read(self):
        self.assertIsNone(front_matter_zone("Body\n---\nzone: restricted\n---\n"))

    def test_any_doubt_means_restricted(self):
        doubts = [
            "---\nzone: restricted\n",  # never closed
            "---\nzone: nonsense\n---\n",  # unknown value
            "---\nzone:\n---\n",  # empty value
            "---\nzone: public # fine\n---\n",  # trailing text
            "---\nzone: public\nzone: restricted\n---\n",  # two keys, one strict
            "---\nzone: public\nzone: public\n---\n",  # two keys, even if equal
            "\n\n---\nzone: public\n---\n",  # front matter after blank lines
        ]
        for text in doubts:
            self.assertIs(front_matter_zone(text), Zone.RESTRICTED, text)

    def test_a_byte_order_mark_and_windows_line_endings_are_handled(self):
        self.assertIs(front_matter_zone("\ufeff---\r\nzone: restricted\r\n---\r\nBody"), Zone.RESTRICTED)
        self.assertIs(front_matter_zone("---\r\nzone: public\r\n---\r\nBody"), Zone.PUBLIC)


if __name__ == "__main__":
    unittest.main()
