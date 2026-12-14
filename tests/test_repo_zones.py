"""Data zones context: which zone a repository's change is in, from the zone map's `repos`. Pure code, no files."""
import unittest

from model_router.domain.zones import Refusal, RefusalCode, Zone, ZoneMap
from tests.support import fixture_zone_map_dict

APP = ("/", "work", "example-app")
LIB = ("/", "work", "example-lib")


def with_repos(repos, resolve=None):
    data = fixture_zone_map_dict()
    data["repos"] = repos
    return ZoneMap.from_dict(data) if resolve is None else ZoneMap.from_dict(data, resolve=resolve)


def listed():
    return with_repos({"/work/example-app": "public", "/work/example-lib": "internal", "/work/example-vault": "restricted"})


class RepoZoneTests(unittest.TestCase):
    def assertUnlisted(self, zone_map, top_level, git_dir):
        with self.assertRaises(Refusal) as caught:
            zone_map.zone_for_repo(top_level, git_dir)
        self.assertIs(caught.exception.code, RefusalCode.UNLISTED_REPO)
        self.assertIn("not listed", str(caught.exception))

    def test_a_zone_map_without_repos_lists_none(self):
        zone_map = ZoneMap.from_dict(fixture_zone_map_dict())
        self.assertUnlisted(zone_map, APP, APP + (".git",))

    def test_a_listed_repo_gives_its_zone(self):
        self.assertIs(listed().zone_for_repo(APP, APP + (".git",)), Zone.PUBLIC)
        self.assertIs(listed().zone_for_repo(LIB, LIB + (".git",)), Zone.INTERNAL)

    def test_restricted_may_be_listed_and_stays_restricted(self):
        vault = ("/", "work", "example-vault")
        self.assertIs(listed().zone_for_repo(vault, vault + (".git",)), Zone.RESTRICTED)

    def test_a_worktree_inside_the_listed_folder_counts_as_that_repo(self):
        worktree = APP + (".claude", "worktrees", "example-branch")
        self.assertIs(listed().zone_for_repo(worktree, APP + (".git",)), Zone.PUBLIC)

    def test_a_worktree_outside_the_listed_folder_is_refused(self):
        self.assertUnlisted(listed(), ("/", "work", "example-app-worktree"), APP + (".git",))

    def test_another_repo_cloned_inside_a_listed_one_is_refused(self):
        other = APP + ("vendor", "example-other")
        self.assertUnlisted(listed(), other, other + (".git",))

    def test_a_submodule_or_a_git_folder_elsewhere_is_refused(self):
        self.assertUnlisted(listed(), APP + ("example-sub",), APP + (".git", "modules", "example-sub"))
        self.assertUnlisted(listed(), APP, ("/", "elsewhere", "example-app.git"))

    def test_a_folder_that_only_starts_with_a_listed_name_is_not_inside_it(self):
        old = ("/", "work", "example-app-old")
        self.assertUnlisted(listed(), old, old + (".git",))

    def test_a_folder_above_a_listed_repo_is_not_that_repo(self):
        self.assertUnlisted(listed(), ("/", "work"), ("/", "work", ".git"))

    def test_matching_is_exact_in_letter_case_and_unicode_composition(self):
        zone_map = with_repos({"/work/Caf\u00e9-App": "internal"})
        exact = ("/", "work", "Caf\u00e9-App")
        self.assertIs(zone_map.zone_for_repo(exact, exact + (".git",)), Zone.INTERNAL)
        for top in (("/", "work", "caf\u00e9-app"), ("/", "Work", "Caf\u00e9-App"), ("/", "work", "Cafe\u0301-App")):
            self.assertUnlisted(zone_map, top, top + (".git",))
        self.assertUnlisted(zone_map, exact, exact + (".GIT",))

    def test_listed_folders_are_compared_after_the_resolver(self):
        zone_map = with_repos({"/link/example-app": "public"}, resolve=lambda path: path.replace("/link/", "/real/"))
        real = ("/", "real", "example-app")
        self.assertIs(zone_map.zone_for_repo(real, real + (".git",)), Zone.PUBLIC)
        link = ("/", "link", "example-app")
        self.assertUnlisted(zone_map, link, link + (".git",))

    def test_a_trailing_slash_is_accepted(self):
        self.assertIs(with_repos({"/work/example-app/": "public"}).zone_for_repo(APP, APP + (".git",)), Zone.PUBLIC)

    def test_an_empty_repos_object_is_accepted(self):
        self.assertUnlisted(with_repos({}), APP, APP + (".git",))


class RepoZoneValidationTests(unittest.TestCase):
    def assertInvalid(self, repos, resolve=None):
        with self.assertRaises(Refusal) as caught:
            with_repos(repos, resolve)
        self.assertIs(caught.exception.code, RefusalCode.ZONE_MAP_INVALID)

    def test_repos_must_be_an_object(self):
        for value in (["/work/example-app"], "/work/example-app", None, 3):
            self.assertInvalid(value)

    def test_each_repo_needs_a_known_zone(self):
        for zone in ("secret", "", None, 1):
            self.assertInvalid({"/work/example-app": zone})

    def test_repo_folders_must_be_absolute_and_plain(self):
        for path in ("work/example-app", "", "/", "//", "/work/../example-app", "/work/./example-app", "/work//example-app",
                     "\\work\\example-app", "~/example-app"):
            self.assertInvalid({path: "public"})

    def test_the_same_folder_twice_is_refused(self):
        self.assertInvalid({"/work/Example-App": "public", "/work/example-app": "internal"})
        self.assertInvalid({"/work/Caf\u00e9-App": "public", "/work/Cafe\u0301-App": "internal"})
        self.assertInvalid({"/link/example-app": "public", "/real/example-app": "internal"},
                           resolve=lambda path: path.replace("/link/", "/real/"))

    def test_a_resolver_that_does_not_give_an_absolute_plain_path_is_refused(self):
        self.assertInvalid({"/work/example-app": "public"}, resolve=lambda path: "relative/path")
        self.assertInvalid({"/work/example-app": "public"}, resolve=lambda path: "/work/../x")


if __name__ == "__main__":
    unittest.main()
