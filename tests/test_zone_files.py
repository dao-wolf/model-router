"""The file-system adapter behind ZoneSource: every refusal case of ADR invariant 10, with the made-up map."""
import json
import os
import unittest

from model_router.adapters.zone_files import FileZoneSource, load_zone_config
from model_router.domain.zones import Refusal, RefusalCode, Zone, ZoneMap
from tests.support import NotesTree, fixture_zone_map_dict, write


class FileZoneSourceTests(unittest.TestCase):
    def setUp(self):
        self.tree = NotesTree()
        self.addCleanup(self.tree.cleanup)
        self.root = self.tree.root
        self.source = FileZoneSource(self.root, ZoneMap.from_dict(fixture_zone_map_dict()))

    def read(self, path):
        return self.source.read_zoned(str(path))

    def assertRefused(self, path, code):
        with self.assertRaises(Refusal) as caught:
            self.read(path)
        self.assertIs(caught.exception.code, code, caught.exception.detail)

    # --- what is allowed to be read -------------------------------------------------
    def test_a_public_file_comes_back_with_its_text_and_zone(self):
        path = write(self.root / "example-notes/shared/a.md", "hello public\n")
        got = self.read(path)
        self.assertIs(got.zone, Zone.PUBLIC)
        self.assertEqual(got.text, "hello public\n")

    def test_internal_and_restricted_files_are_classified_not_hidden(self):
        write(self.root / "example-notes/team/a.md")
        write(self.root / "example-notes/private/a.md")
        self.assertIs(self.read(self.root / "example-notes/team/a.md").zone, Zone.INTERNAL)
        self.assertIs(self.read(self.root / "example-notes/private/a.md").zone, Zone.RESTRICTED)

    def test_a_front_matter_that_is_stricter_than_the_folder_wins(self):
        write(self.root / "example-notes/shared/a.md", "---\nzone: internal\n---\nBody\n")
        self.assertIs(self.read(self.root / "example-notes/shared/a.md").zone, Zone.INTERNAL)

    def test_a_front_matter_cannot_loosen_a_folder(self):
        write(self.root / "example-notes/team/a.md", "---\nzone: public\n---\nBody\n")
        self.assertIs(self.read(self.root / "example-notes/team/a.md").zone, Zone.INTERNAL)

    def test_a_symlink_to_another_public_file_is_public(self):
        target = write(self.root / "example-notes/shared/target.md", "t")
        link = self.root / "example-notes/shared/link.md"
        os.symlink(target, link)
        self.assertIs(self.read(link).zone, Zone.PUBLIC)

    # --- refusal cases ---------------------------------------------------------------
    def test_a_restricted_front_matter_is_refused_even_in_a_public_folder(self):
        write(self.root / "example-notes/shared/a.md", "---\nzone: restricted\n---\nBody\n")
        self.assertRefused(self.root / "example-notes/shared/a.md", RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_a_doubtful_front_matter_is_refused(self):
        write(self.root / "example-notes/shared/a.md", "---\nzone: maybe\n---\nBody\n")
        self.assertRefused(self.root / "example-notes/shared/a.md", RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_an_excluded_folder_is_refused(self):
        self.assertRefused(write(self.root / "example-notes/archive/a.md"), RefusalCode.EXCLUDED_FOLDER)

    def test_a_held_back_name_is_refused(self):
        self.assertRefused(write(self.root / "example-notes/shared/example-needs-review/a.md"), RefusalCode.HELD_BACK_NAME)

    def test_an_unmapped_folder_is_refused(self):
        self.assertRefused(write(self.root / "example-notes/other/a.md"), RefusalCode.UNMAPPED_FOLDER)
        self.assertRefused(write(self.root / "a.md"), RefusalCode.UNMAPPED_FOLDER)

    def test_a_path_outside_the_root_is_refused(self):
        self.assertRefused(write(self.tree.outside / "a.md"), RefusalCode.OUTSIDE_ROOT)

    def test_dot_dot_out_of_the_root_is_refused(self):
        write(self.root / "example-notes/shared/a.md")
        write(self.tree.outside / "a.md")
        sneaky = self.root / "example-notes/shared/../../../outside/a.md"
        self.assertRefused(sneaky, RefusalCode.OUTSIDE_ROOT)

    def test_dot_dot_into_an_excluded_folder_is_refused(self):
        write(self.root / "example-notes/archive/a.md")
        write(self.root / "example-notes/shared/keep.md")
        sneaky = self.root / "example-notes/shared/../archive/a.md"
        self.assertRefused(sneaky, RefusalCode.EXCLUDED_FOLDER)

    def test_dot_dot_into_a_restricted_folder_is_never_public(self):
        write(self.root / "example-notes/private/a.md")
        write(self.root / "example-notes/shared/keep.md")
        sneaky = self.root / "example-notes/shared/../private/a.md"
        self.assertIs(self.read(sneaky).zone, Zone.RESTRICTED)

    def test_a_symlink_that_lands_outside_the_root_is_refused(self):
        target = write(self.tree.outside / "a.md")
        link = self.root / "example-notes/shared/link.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        self.assertRefused(link, RefusalCode.OUTSIDE_ROOT)

    def test_a_symlink_that_lands_in_an_excluded_folder_is_refused(self):
        target = write(self.root / "example-notes/archive/a.md")
        link = self.root / "example-notes/shared/link.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        self.assertRefused(link, RefusalCode.EXCLUDED_FOLDER)

    def test_a_symlink_from_public_to_restricted_is_restricted(self):
        target = write(self.root / "example-notes/private/a.md")
        link = self.root / "example-notes/shared/link.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        self.assertIs(self.read(link).zone, Zone.RESTRICTED)

    def test_a_symlink_that_sits_in_a_restricted_folder_stays_restricted_even_if_it_points_at_public_text(self):
        target = write(self.root / "example-notes/shared/a.md")
        link = self.root / "example-notes/private/link.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        self.assertIs(self.read(link).zone, Zone.RESTRICTED)

    def test_a_symlink_that_sits_in_an_excluded_folder_is_refused_even_if_it_points_at_public_text(self):
        target = write(self.root / "example-notes/shared/a.md")
        link = self.root / "example-notes/archive/link.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, link)
        self.assertRefused(link, RefusalCode.EXCLUDED_FOLDER)

    def test_a_symlinked_folder_to_a_held_back_name_is_refused(self):
        real = self.root / "example-notes/shared/example-needs-review"
        write(real / "a.md")
        link = self.root / "example-notes/shared/innocent"
        os.symlink(real, link)
        self.assertRefused(link / "a.md", RefusalCode.HELD_BACK_NAME)

    def test_a_symlink_outside_the_root_that_points_in_is_refused(self):
        target = write(self.root / "example-notes/shared/a.md")
        link = self.tree.outside / "link.md"
        os.symlink(target, link)
        self.assertRefused(link, RefusalCode.OUTSIDE_ROOT)

    def test_a_missing_file_is_refused(self):
        self.assertRefused(self.root / "example-notes/shared/nope.md", RefusalCode.NO_FILE)

    def test_a_missing_file_is_said_to_be_missing_not_unreadable(self):
        write(self.root / "example-notes/shared/a.md")
        for path in ("example-notes/shared/nope.md", "example-notes/shared/a.md/below-a-file"):
            with self.assertRaises(Refusal) as caught:
                FileZoneSource(self.root, ZoneMap.from_dict(fixture_zone_map_dict())).read_zoned(str(self.root / path))
            self.assertEqual(caught.exception.detail, "there is no file at that path")

    def test_a_folder_is_refused(self):
        (self.root / "example-notes/shared/sub").mkdir(parents=True)
        self.assertRefused(self.root / "example-notes/shared/sub", RefusalCode.UNREADABLE)

    def test_text_that_is_not_utf8_is_refused(self):
        write(self.root / "example-notes/shared/a.md", b"\xff\xfe\x00bad", binary=True)
        self.assertRefused(self.root / "example-notes/shared/a.md", RefusalCode.UNREADABLE)

    def test_a_hard_link_is_refused(self):
        original = write(self.root / "example-notes/private/a.md")
        (self.root / "example-notes/shared").mkdir(parents=True)
        os.link(original, self.root / "example-notes/shared/b.md")
        self.assertRefused(self.root / "example-notes/shared/b.md", RefusalCode.UNREADABLE)

    def test_a_file_over_the_size_limit_is_refused(self):
        small = FileZoneSource(self.root, ZoneMap.from_dict(fixture_zone_map_dict()), max_bytes=10)
        write(self.root / "example-notes/shared/a.md", "x" * 11)
        with self.assertRaises(Refusal) as caught:
            small.read_zoned(str(self.root / "example-notes/shared/a.md"))
        self.assertIs(caught.exception.code, RefusalCode.TOO_LARGE)

    def test_a_missing_root_is_refused(self):
        gone = FileZoneSource(self.tree.base / "no-such-root", ZoneMap.from_dict(fixture_zone_map_dict()))
        with self.assertRaises(Refusal) as caught:
            gone.read_zoned(str(self.root / "example-notes/shared/a.md"))
        self.assertIs(caught.exception.code, RefusalCode.ZONE_MAP_UNAVAILABLE)


class ZoneConfigTests(unittest.TestCase):
    def setUp(self):
        self.tree = NotesTree()
        self.addCleanup(self.tree.cleanup)

    def assertRefused(self, path, code):
        with self.assertRaises(Refusal) as caught:
            load_zone_config(path)
        self.assertIs(caught.exception.code, code, caught.exception.detail)

    def test_a_good_file_gives_a_working_source(self):
        write(self.tree.root / "example-notes/shared/a.md", "ok")
        source = load_zone_config(self.tree.config_file())
        self.assertIs(source.read_zoned(str(self.tree.root / "example-notes/shared/a.md")).zone, Zone.PUBLIC)

    def test_a_missing_file_is_refused(self):
        self.assertRefused(self.tree.base / "nope.json", RefusalCode.ZONE_MAP_UNAVAILABLE)

    @unittest.skipIf(os.geteuid() == 0, "root can read anything")
    def test_an_unreadable_file_is_refused(self):
        path = self.tree.config_file()
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        self.assertRefused(path, RefusalCode.ZONE_MAP_UNAVAILABLE)

    def test_a_file_that_is_not_json_is_refused(self):
        path = self.tree.base / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        self.assertRefused(path, RefusalCode.ZONE_MAP_INVALID)

    def test_an_unknown_version_is_refused(self):
        self.assertRefused(self.tree.config_file(version=2), RefusalCode.ZONE_MAP_VERSION)

    def test_a_missing_or_relative_root_is_refused(self):
        data = fixture_zone_map_dict()
        path = self.tree.base / "noroot.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertRefused(path, RefusalCode.ZONE_MAP_INVALID)
        self.assertRefused(self.tree.config_file(root="relative/root"), RefusalCode.ZONE_MAP_INVALID)

    def test_a_bad_map_inside_a_good_file_is_refused(self):
        self.assertRefused(self.tree.config_file(folders={"example-notes/shared": "everyone"}), RefusalCode.ZONE_MAP_INVALID)

    def test_a_config_file_inside_the_repo_is_refused(self):
        path = self.tree.config_file()
        with self.assertRaises(Refusal) as caught:
            load_zone_config(path, forbidden_inside=self.tree.base)
        self.assertIs(caught.exception.code, RefusalCode.ZONE_MAP_INVALID)
        self.assertIn("repository", caught.exception.detail)


if __name__ == "__main__":
    unittest.main()
