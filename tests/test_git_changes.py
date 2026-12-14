"""The git adapter for the ChangeSource port, against made-up repositories built in a temporary folder with the real git."""
import json
import os
import pathlib
import sys
import tempfile
import unicodedata
import unittest

from model_router.adapters.git_changes import GitChangeSource
from model_router.adapters.zone_files import load_zone_config
from model_router.domain.zones import Refusal, RefusalCode, Zone, ZoneMap
from tests.support import GIT_ENV, commit, fixture_zone_map_dict, git, made_up_repo, write


class RepoCase(unittest.TestCase):
    """A made-up repository `example-app`: main has one commit, then the branch `feature` adds a line."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(os.path.realpath(self._tmp.name))
        self.repo = made_up_repo(self.base / "example-app")

    def source(self, repos=None, max_bytes=None, environ=None, git_program=None, root=None, timeout_seconds=None):
        data = fixture_zone_map_dict()
        data["repos"] = {str(self.repo): "internal"} if repos is None else repos
        zone_map = ZoneMap.from_dict(data, resolve=os.path.realpath)
        kwargs = {} if max_bytes is None else {"max_bytes": max_bytes}
        if git_program is not None:
            kwargs["git"] = git_program
        if timeout_seconds is not None:
            kwargs["timeout_seconds"] = timeout_seconds
        root = self.base / "root" if root is None else root
        return GitChangeSource(zone_map, str(root), environ=GIT_ENV if environ is None else environ, **kwargs)

    def refused(self, path, staged=False, **kwargs):
        with self.assertRaises(Refusal) as caught:
            self.source(**kwargs).read_change(str(path), staged)
        return caught.exception


class BranchChangeTests(RepoCase):
    def test_the_branch_change_since_main_is_read_with_the_repos_zone(self):
        change = self.source().read_change(str(self.repo), staged=False)
        self.assertIs(change.zone, Zone.INTERNAL)
        self.assertIn("+line two BRANCH-CANARY-1001", change.text)
        self.assertIn("app.py", change.text)

    def test_commits_made_on_main_after_the_branch_left_are_not_included(self):
        git(self.repo, "switch", "-q", "main")
        commit(self.repo, "main-only.txt", "MAIN-ONLY-CANARY\n")
        git(self.repo, "switch", "-q", "feature")
        text = self.source().read_change(str(self.repo), staged=False).text
        self.assertIn("BRANCH-CANARY-1001", text)
        self.assertNotIn("MAIN-ONLY-CANARY", text)

    def test_staged_unstaged_and_untracked_work_is_not_in_the_branch_change(self):
        write(self.repo / "app.py", "line one\nline two BRANCH-CANARY-1001\nSTAGED-CANARY\n")
        git(self.repo, "add", "app.py")
        write(self.repo / "app.py", "line one\nline two BRANCH-CANARY-1001\nSTAGED-CANARY\nUNSTAGED-CANARY\n")
        write(self.repo / "untracked.txt", "UNTRACKED-CANARY\n")
        text = self.source().read_change(str(self.repo), staged=False).text
        self.assertIn("BRANCH-CANARY-1001", text)
        for left_out in ("STAGED-CANARY", "UNSTAGED-CANARY", "UNTRACKED-CANARY"):
            self.assertNotIn(left_out, text)

    def test_a_folder_inside_the_repo_reads_the_whole_repos_change(self):
        (self.repo / "src").mkdir()
        self.assertIn("BRANCH-CANARY-1001", self.source().read_change(str(self.repo / "src"), staged=False).text)

    def test_a_branch_with_nothing_since_main_has_no_change(self):
        git(self.repo, "switch", "-q", "main")
        error = self.refused(self.repo)
        self.assertIs(error.code, RefusalCode.NO_CHANGE)
        self.assertIn("no commits on this branch since main", str(error))

    def test_a_repo_without_a_branch_named_main_is_refused(self):
        git(self.repo, "branch", "-q", "-m", "main", "trunk")
        error = self.refused(self.repo)
        self.assertIs(error.code, RefusalCode.NO_BASE)
        self.assertIn("main", str(error))

    def test_a_tag_named_main_is_not_taken_for_the_branch(self):
        git(self.repo, "branch", "-q", "-m", "main", "trunk")
        git(self.repo, "tag", "main", "feature")
        self.assertIs(self.refused(self.repo).code, RefusalCode.NO_BASE)


class StagedChangeTests(RepoCase):
    def test_only_the_staged_change_is_read(self):
        write(self.repo / "app.py", "line one\nline two BRANCH-CANARY-1001\nSTAGED-CANARY\n")
        git(self.repo, "add", "app.py")
        write(self.repo / "app.py", "line one\nline two BRANCH-CANARY-1001\nSTAGED-CANARY\nUNSTAGED-CANARY\n")
        write(self.repo / "untracked.txt", "UNTRACKED-CANARY\n")
        change = self.source().read_change(str(self.repo), staged=True)
        self.assertIs(change.zone, Zone.INTERNAL)
        self.assertIn("+STAGED-CANARY", change.text)
        for left_out in ("+line two BRANCH-CANARY-1001", "UNSTAGED-CANARY", "UNTRACKED-CANARY"):
            self.assertNotIn(left_out, change.text)

    def test_nothing_staged_means_no_change(self):
        error = self.refused(self.repo, staged=True)
        self.assertIs(error.code, RefusalCode.NO_CHANGE)
        self.assertIn("nothing is staged", str(error))


class WhichRepoTests(RepoCase):
    def test_an_unlisted_repo_is_refused(self):
        self.assertIs(self.refused(self.repo, repos={}).code, RefusalCode.UNLISTED_REPO)

    def test_the_zone_comes_from_the_map(self):
        change = self.source(repos={str(self.repo): "public"}).read_change(str(self.repo), staged=False)
        self.assertIs(change.zone, Zone.PUBLIC)

    def test_a_worktree_inside_the_repo_folder_counts_as_the_repo(self):
        worktree = self.repo / ".claude" / "worktrees" / "example-wt"
        git(self.repo, "worktree", "add", "-q", "-b", "example-wt", str(worktree), "feature")
        commit(worktree, "wt.txt", "WORKTREE-CANARY\n")
        change = self.source().read_change(str(worktree), staged=False)
        self.assertIs(change.zone, Zone.INTERNAL)
        self.assertIn("WORKTREE-CANARY", change.text)

    def test_a_worktree_outside_the_repo_folder_is_refused(self):
        worktree = self.base / "example-app-wt"
        git(self.repo, "worktree", "add", "-q", "-b", "example-wt", str(worktree), "feature")
        self.assertIs(self.refused(worktree).code, RefusalCode.UNLISTED_REPO)

    def test_another_repo_inside_the_listed_folder_is_refused(self):
        other = self.repo / "vendor" / "example-other"
        other.mkdir(parents=True)
        git(other, "init", "-q")
        commit(other, "other.txt", "OTHER-CANARY\n")
        self.assertIs(self.refused(other).code, RefusalCode.UNLISTED_REPO)

    def test_a_link_to_the_repo_is_followed_to_where_it_really_is(self):
        link = self.base / "example-link"
        link.symlink_to(self.repo)
        self.assertIs(self.source().read_change(str(link), staged=False).zone, Zone.INTERNAL)

    def test_a_listed_folder_given_through_a_link_matches_the_real_repo(self):
        link = self.base / "example-link"
        link.symlink_to(self.repo)
        self.assertIs(self.source(repos={str(link): "public"}).read_change(str(self.repo), staged=False).zone, Zone.PUBLIC)

    def test_a_listed_folder_spelled_in_another_letter_case_is_refused(self):
        error = self.refused(self.repo, repos={str(self.base / "EXAMPLE-APP"): "internal"})
        self.assertIs(error.code, RefusalCode.UNLISTED_REPO)

    def test_a_path_typed_in_another_letter_case_matches_on_a_disk_that_ignores_case(self):
        typed = self.base / "EXAMPLE-APP"
        if not typed.is_dir():
            self.skipTest("this disk tells letter case apart, so the typed path is another folder")
        self.assertIs(self.source().read_change(str(typed), staged=False).zone, Zone.INTERNAL)

    def test_a_folder_that_is_not_in_a_repo_is_refused(self):
        plain = self.base / "plain"
        plain.mkdir()
        error = self.refused(plain, repos={str(plain): "public"})
        self.assertIs(error.code, RefusalCode.NOT_A_REPO)
        self.assertIn("not inside a git repository", str(error))

    def test_a_path_with_no_folder_is_refused(self):
        error = self.refused(self.base / "missing")
        self.assertIs(error.code, RefusalCode.NOT_A_REPO)
        self.assertIn("no folder at that path", str(error))
        self.assertIs(self.refused(self.repo / "app.py").code, RefusalCode.NOT_A_REPO)

    def test_git_variables_from_the_callers_environment_are_ignored(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        git(elsewhere, "init", "-q")
        commit(elsewhere, "e.txt", "ELSEWHERE-CANARY\n")
        environ = {**GIT_ENV, "GIT_DIR": str(elsewhere / ".git"), "GIT_WORK_TREE": str(elsewhere)}
        text = self.source(environ=environ).read_change(str(self.repo), staged=False).text
        self.assertIn("BRANCH-CANARY-1001", text)
        self.assertNotIn("ELSEWHERE-CANARY", text)

    def test_what_git_reports_is_resolved_before_it_is_matched(self):
        link = self.base / "example-link"
        link.symlink_to(self.repo)
        fake = write(self.base / "fake-git.py", (
            f"#!{sys.executable}\nimport sys\nargs = sys.argv[1:]\n"
            f"if 'rev-parse' in args: print({str(link)!r}); print({str(link / '.git')!r})\n"
            "elif 'merge-base' in args: print('0' * 40)\n"
            "elif '--raw' in args: pass\n"
            "else: print('diff --git a/x b/x made-up REPORTED-CANARY')\n"))
        fake.chmod(0o755)
        change = self.source(git_program=str(fake)).read_change(str(self.repo), staged=False)
        self.assertIs(change.zone, Zone.INTERNAL)
        self.assertIn("REPORTED-CANARY", change.text)

    def test_a_git_that_cannot_be_run_refuses(self):
        error = self.refused(self.repo, git_program=str(self.base / "no-such-git"))
        self.assertIs(error.code, RefusalCode.UNREADABLE)
        self.assertIn("git cannot be run", str(error))


class FileNameTests(RepoCase):
    """File names reach the deny-list screen as the letters they are, not as git's octal escapes."""

    def test_a_file_name_with_letters_beyond_ascii_is_read_as_it_is(self):
        commit(self.repo, "notes-caf\u00e9-canary.txt", "made-up line\n")
        text = unicodedata.normalize("NFC", self.source().read_change(str(self.repo), staged=False).text)
        self.assertIn("b/notes-caf\u00e9-canary.txt", text)
        self.assertNotIn("\\303", text)

    def test_a_control_character_in_a_file_name_stays_quoted(self):
        commit(self.repo, "notes\tcanary.txt", "made-up line\n")
        text = self.source().read_change(str(self.repo), staged=False).text
        self.assertIn("b/notes\\tcanary.txt", text)
        self.assertNotIn("notes\tcanary", text)


class SubmoduleTests(RepoCase):
    """A submodule's `.git` file can point at any repository on the disk. Reading a change reads nothing from it."""

    def test_a_submodule_log_setting_reads_nothing_from_the_repository_it_points_at(self):
        other = made_up_repo(self.base / "example-other")
        git(other, "commit", "-q", "--allow-empty", "-m", "FOREIGN-SUBJECT-CANARY")
        first, last = (git(other, "rev-parse", ref).strip() for ref in ("HEAD~1", "HEAD"))
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{first},sub")
        git(self.repo, "commit", "-q", "-m", "made-up submodule")
        git(self.repo, "switch", "-q", "-c", "topic")
        (self.repo / "sub").mkdir(exist_ok=True)
        write(self.repo / "sub" / ".git", f"gitdir: {other / '.git'}\n")
        git(self.repo, "update-index", "--cacheinfo", f"160000,{last},sub")
        commit(self.repo, "app.py", "line one\nTOPIC-CANARY-5150\n")
        git(self.repo, "config", "diff.submodule", "log")
        control = git(self.repo, "diff", "main", "HEAD")
        self.assertIn("FOREIGN-SUBJECT-CANARY", control, "the control did not read the other repository, so the test proves nothing")
        text = self.source().read_change(str(self.repo), staged=False).text
        self.assertIn("TOPIC-CANARY-5150", text)
        self.assertNotIn("FOREIGN-SUBJECT-CANARY", text)
        git(self.repo, "update-index", "--cacheinfo", f"160000,{first},sub")
        write(self.repo / "app.py", "line one\nSTAGED-CANARY-6060\n")
        git(self.repo, "add", "app.py")
        self.assertIn("FOREIGN-SUBJECT-CANARY", git(self.repo, "diff", "--staged"), "the staged control proves nothing")
        staged = self.source().read_change(str(self.repo), staged=True).text
        self.assertIn("STAGED-CANARY-6060", staged)
        self.assertNotIn("FOREIGN-SUBJECT-CANARY", staged)


class LimitsTests(RepoCase):
    def test_a_change_over_the_size_limit_is_refused(self):
        commit(self.repo, "big.txt", "made-up line\n" * 200)
        error = self.refused(self.repo, max_bytes=500)
        self.assertIs(error.code, RefusalCode.TOO_LARGE)
        self.assertIn("500", str(error))

    def test_a_change_at_the_limit_is_read(self):
        size = len(self.source().read_change(str(self.repo), staged=False).text.encode("utf-8"))
        self.assertIn("BRANCH-CANARY-1001", self.source(max_bytes=size).read_change(str(self.repo), staged=False).text)
        self.assertIs(self.refused(self.repo, max_bytes=size - 1).code, RefusalCode.TOO_LARGE)

    def test_a_change_that_is_not_utf8_text_is_refused(self):
        (self.repo / "latin.txt").write_bytes(b"caf\xe9 made-up\n")
        git(self.repo, "add", "latin.txt")
        git(self.repo, "commit", "-q", "-m", "made-up latin-1 text")
        self.assertIs(self.refused(self.repo).code, RefusalCode.UNREADABLE)


class RepoConfigRunsNoProgramTests(RepoCase):
    """A repository's own settings can name programs for git to run. Reading a change must run none of them. One setting
    per test, each with its own marker and a plain git command that is seen to run it, so no setting hides another."""

    def setUp(self):
        super().setUp()
        write(self.repo / ".gitattributes", "*.py diff=example\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-q", "-m", "made-up attributes")
        write(self.repo / "app.py", "line one\nline two BRANCH-CANARY-1001\nSTAGED-CANARY\n")
        git(self.repo, "add", "app.py")
        self.marker = self.base / "ran.txt"
        self.script = write(self.base / "tool.py", f"open({str(self.marker)!r}, 'a').write('ran\\n')\n")

    def assert_not_run(self, setting, *control):
        git(self.repo, "config", setting, f"{sys.executable} {self.script}")
        for staged, expected in ((False, "BRANCH-CANARY-1001"), (True, "STAGED-CANARY")):
            try:
                text = self.source().read_change(str(self.repo), staged).text
            finally:  # said first: a program that ran can also upset the reading, and that is not the point here
                self.assertFalse(self.marker.exists(), f"the program named in {setting} was run")
            self.assertIn(expected, text)
        git(self.repo, *control)
        self.assertTrue(self.marker.exists(), "the control did not run the program, so the test proves nothing")

    def test_no_external_diff_runs(self):
        self.assert_not_run("diff.external", "diff", "main", "HEAD")

    def test_no_text_converter_runs(self):
        self.assert_not_run("diff.example.textconv", "diff", "main", "HEAD")  # main to HEAD changes a *.py file

    def test_no_file_system_monitor_runs(self):
        self.assert_not_run("core.fsmonitor", "status")


HELD_BACK = "example-needs-review"  # the fixture zone map's held-back name
EXCLUDED = "example-notes/archive"  # the fixture zone map's excluded folder, below the root
RESTRICTED_NOTE = "---\nzone: restricted\n---\nRESTRICTED-CANARY\n"
INTERNAL_NOTE = "---\nzone: internal\n---\nINTERNAL-CANARY\n"


class ChangedFileCase(RepoCase):
    def public(self, **kwargs):
        return self.source(repos={str(self.repo): "public"}, **kwargs)

    def public_refusal(self, staged=False, **kwargs):
        with self.assertRaises(Refusal) as caught:
            self.public(**kwargs).read_change(str(self.repo), staged)
        return caught.exception.code

    def public_zone(self, staged=False, **kwargs):
        return self.public(**kwargs).read_change(str(self.repo), staged).zone

    def on_main(self, path, text):
        """Put a file on main, under the feature branch, so the branch can change or remove it."""
        git(self.repo, "switch", "-q", "main")
        commit(self.repo, path, text)
        git(self.repo, "switch", "-q", "feature")
        git(self.repo, "rebase", "-q", "main")


class HeldBackInAChangeTests(ChangedFileCase):
    def test_a_held_back_name_in_a_changed_path_refuses_a_listed_public_repo(self):
        commit(self.repo, f"{HELD_BACK}/draft.md", "held back body\n")
        self.assertIs(self.public_refusal(), RefusalCode.HELD_BACK_NAME)

    def test_a_held_back_name_in_a_staged_path_is_refused_whatever_its_letter_case(self):
        write(self.repo / "src" / f"notes-{HELD_BACK.upper()}.txt", "held back body\n")
        git(self.repo, "add", "-A")
        self.assertIs(self.public_refusal(staged=True), RefusalCode.HELD_BACK_NAME)

    def test_removing_or_renaming_away_a_held_back_file_is_refused(self):
        self.on_main(f"{HELD_BACK}.md", "held back body\n" * 5)
        git(self.repo, "mv", f"{HELD_BACK}.md", "plain.md")
        self.assertIs(self.public_refusal(staged=True), RefusalCode.HELD_BACK_NAME)
        git(self.repo, "commit", "-q", "-m", "made-up rename")
        self.assertIs(self.public_refusal(), RefusalCode.HELD_BACK_NAME)

    def test_renaming_a_file_to_a_held_back_name_is_refused(self):
        self.on_main("plain.md", "made-up line\n" * 5)
        git(self.repo, "mv", "plain.md", f"{HELD_BACK}.md")
        self.assertIs(self.public_refusal(staged=True), RefusalCode.HELD_BACK_NAME)

    def test_a_held_back_name_in_the_repositorys_own_folders_is_refused(self):
        worktree = self.repo / ".claude" / HELD_BACK
        git(self.repo, "worktree", "add", "-q", "-b", "example-wt", str(worktree), "feature")
        with self.assertRaises(Refusal) as caught:
            self.public().read_change(str(worktree), staged=False)
        self.assertIs(caught.exception.code, RefusalCode.HELD_BACK_NAME)


class FrontMatterInAChangeTests(ChangedFileCase):
    def test_a_changed_file_whose_front_matter_asks_for_restricted_is_refused(self):
        commit(self.repo, "notes.md", RESTRICTED_NOTE)
        self.assertIs(self.public_refusal(), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_the_change_takes_the_strictest_zone_a_changed_file_asks_for(self):
        commit(self.repo, "notes.md", INTERNAL_NOTE)
        commit(self.repo, "plain.md", "---\nzone: public\n---\nmade-up text\n")
        self.assertIs(self.public_zone(), Zone.INTERNAL)

    def test_removing_restricted_front_matter_or_the_file_is_still_refused(self):
        self.on_main("notes.md", RESTRICTED_NOTE)
        commit(self.repo, "notes.md", "RESTRICTED-CANARY\n")
        self.assertIs(self.public_refusal(), RefusalCode.FRONT_MATTER_RESTRICTED)
        git(self.repo, "rm", "-q", "notes.md")
        git(self.repo, "commit", "-q", "-m", "made-up removal")
        self.assertIs(self.public_refusal(), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_a_restricted_file_renamed_among_other_changes_is_refused(self):
        self.on_main("notes.md", RESTRICTED_NOTE)
        git(self.repo, "mv", "notes.md", "plain.md")
        commit(self.repo, "zz-other.md", "made-up line\n")  # a second file: a rename read as one entry would misread it
        self.assertIs(self.public_refusal(), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_a_file_that_becomes_a_link_has_the_links_content_checked(self):
        self.on_main("notes.md", "made-up line\n")
        holder = write(self.base / "target.txt", RESTRICTED_NOTE)  # a link's content is its target, any text at all
        blob = git(self.repo, "hash-object", "-w", str(holder)).strip()
        git(self.repo, "update-index", "--cacheinfo", f"120000,{blob},notes.md")
        self.assertIs(self.public_refusal(staged=True), RefusalCode.FRONT_MATTER_RESTRICTED)
        git(self.repo, "commit", "-q", "-m", "made-up link")
        self.assertIs(self.public_refusal(), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_front_matter_is_read_from_git_and_not_from_the_working_folder(self):
        write(self.repo / "notes.md", RESTRICTED_NOTE)
        git(self.repo, "add", "notes.md")
        write(self.repo / "notes.md", "tidied in the working folder\n")
        self.assertIs(self.public_refusal(staged=True), RefusalCode.FRONT_MATTER_RESTRICTED)
        write(self.repo / "notes.md", "made-up staged text\n")
        git(self.repo, "add", "notes.md")
        write(self.repo / "notes.md", RESTRICTED_NOTE)
        self.assertIs(self.public_zone(staged=True), Zone.PUBLIC)

    def test_a_file_over_the_size_limit_still_has_its_front_matter_read(self):
        filler = "made-up line\n" * 300
        self.on_main("big.md", RESTRICTED_NOTE + filler)
        commit(self.repo, "big.md", RESTRICTED_NOTE + filler + "one more\n")
        self.assertIs(self.public_refusal(max_bytes=2000), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_a_file_over_the_size_limit_with_no_front_matter_does_not_stop_the_change(self):
        filler = "made-up line\n" * 300
        self.on_main("big.md", filler)
        commit(self.repo, "big.md", filler + "one more\n")
        self.assertIs(self.public_zone(max_bytes=2000), Zone.PUBLIC)

    def test_a_file_over_the_size_limit_on_one_line_does_not_stop_the_change(self):
        self.on_main("flat.json", "{" + "made-up words " * 300 + "}")
        git(self.repo, "mv", "flat.json", "moved.json")  # a rename, so the change stays small while the file does not
        git(self.repo, "commit", "-q", "-m", "made-up rename")
        self.assertIs(self.public_zone(max_bytes=2000), Zone.PUBLIC)

    def test_a_fence_cut_by_the_size_limit_is_doubtful_so_it_is_refused(self):
        start = "\n" * 1998 + "---\nzone: restricted\n---\n"  # the limit falls after the second dash
        self.on_main("cut.md", start)
        commit(self.repo, "cut.md", start + "one more\n")
        self.assertIs(self.public_refusal(max_bytes=1999), RefusalCode.FRONT_MATTER_RESTRICTED)

    def test_a_file_blank_up_to_the_size_limit_is_doubtful_so_it_is_refused(self):
        blank = "\n" * 3000
        self.on_main("big.md", blank + RESTRICTED_NOTE)
        commit(self.repo, "big.md", blank + RESTRICTED_NOTE + "one more\n")
        self.assertIs(self.public_refusal(max_bytes=2000), RefusalCode.FRONT_MATTER_RESTRICTED)


class UnderTheRootTests(ChangedFileCase):
    """A repository under the zone map's root: a changed file there is no freer than the same file read on its own."""

    def test_a_changed_file_in_an_excluded_folder_is_refused(self):
        commit(self.repo, f"{EXCLUDED}/old.md", "made-up line\n")
        self.assertIs(self.public_refusal(root=self.repo), RefusalCode.EXCLUDED_FOLDER)

    def test_excluded_folders_name_nothing_outside_the_root(self):
        commit(self.repo, f"{EXCLUDED}/old.md", "made-up line\n")
        self.assertIs(self.public_zone(root=self.base / "root"), Zone.PUBLIC)

    def test_a_changed_file_in_a_stricter_mapped_folder_makes_the_change_stricter(self):
        commit(self.repo, "example-notes/team/a.md", "made-up line\n")
        self.assertIs(self.public_zone(root=self.repo), Zone.INTERNAL)
        commit(self.repo, "example-notes/private/b.md", "made-up line\n")
        self.assertIs(self.public_zone(root=self.repo), Zone.RESTRICTED)

    def test_a_looser_mapped_folder_never_loosens_the_repos_zone(self):
        commit(self.repo, "example-notes/shared/a.md", "made-up line\n")
        change = self.source(root=self.repo).read_change(str(self.repo), staged=False)
        self.assertIs(change.zone, Zone.INTERNAL)


class ReadingFailureTests(ChangedFileCase):
    def fake_git(self, body):
        fake = write(self.base / "fake-git.py", (
            f"#!{sys.executable}\nimport os, sys, time\nargs = sys.argv[1:]\n"
            f"if 'rev-parse' in args: print({str(self.repo)!r}); print({str(self.repo / '.git')!r})\n"
            "elif 'merge-base' in args: print('0' * 40)\n") + body)
        fake.chmod(0o755)
        return str(fake)

    def test_a_change_that_moves_while_it_is_read_is_refused(self):
        seen = str(self.base / "seen")
        fake = self.fake_git(
            "elif '--raw' in args:\n"
            f"    later = os.path.exists({seen!r})\n"
            f"    open({seen!r}, 'w').close()\n"
            "    sys.stdout.write(':000000 100644 ' + '0' * 40 + ' ' + '0' * 40 + ' A\\0' + ('two' if later else 'one') + '\\0')\n"
            "elif 'cat-file' in args: pass\n"
            "else: print('diff --git a/one b/one made-up')\n")
        error = self.refused(self.repo, git_program=fake)
        self.assertIs(error.code, RefusalCode.UNREADABLE)
        self.assertIn("changed while it was read", str(error))

    def test_a_git_query_that_times_out_says_so(self):
        fake = write(self.base / "slow-git.py", f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
        fake.chmod(0o755)
        error = self.refused(self.repo, git_program=str(fake), timeout_seconds=1)
        self.assertIs(error.code, RefusalCode.UNREADABLE)
        self.assertIn("took longer than 1 seconds", str(error))

    def test_a_git_read_that_times_out_says_so(self):
        fake = self.fake_git("elif '--raw' in args: pass\nelse: time.sleep(30)\n")
        error = self.refused(self.repo, git_program=fake, timeout_seconds=2)
        self.assertIs(error.code, RefusalCode.UNREADABLE)
        self.assertIn("took longer than 2 seconds", str(error))


class ZoneConfigFileTests(unittest.TestCase):
    def test_the_zone_configuration_file_resolves_listed_repo_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(os.path.realpath(tmp))
            (base / "real-app").mkdir()
            (base / "link-app").symlink_to(base / "real-app")
            data = fixture_zone_map_dict()
            data.update(root=str(base), repos={str(base / "link-app"): "public"})
            config = write(base / "zone-map.json", json.dumps(data))
            zone_map = load_zone_config(config).zone_map
            real = (base / "real-app").parts
            self.assertIs(zone_map.zone_for_repo(real, real + (".git",)), Zone.PUBLIC)


if __name__ == "__main__":
    unittest.main()
