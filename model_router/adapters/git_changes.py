"""Adapter for the ChangeSource port: reads a repository's change with git, where the repository is.

The repository's zone comes only from the zone map's `repos`, matched on the resolved paths git reports, and it is
decided before any change is read. Then the change's files can only make it stricter or refuse it: each path, and the
front matter of each file as git holds it, before the change and after it. The repository's own settings may name
programs for git to run (an external diff, a text converter, a file-system monitor); none of them is run. Nor is
anything read from a submodule, whose `.git` file can point at any repository on the disk. Git variables in the caller's
environment are dropped, so they cannot point git at another repository. File names come through as the letters they
are, so the deny-list screen sees them; git still quotes control characters.
"""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Mapping, NamedTuple

from model_router.adapters.zone_files import DEFAULT_MAX_BYTES, parts_below
from model_router.domain.zones import Refusal, RefusalCode, Zone, ZonedText, ZoneMap, with_front_matter

BASE_BRANCH = "refs/heads/main"  # the full name, so a tag called main is never taken for the branch
_SAFE = ("--no-pager", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false", "-c", "diff.submodule=short")
_DIFF = ("--no-color", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all")
# Every file the change holds, NUL separated, with a renamed file as the one removed and the one added.
_LIST = ("--raw", "-z", "--no-abbrev", "--no-renames")
_FILE_MODES = ("10", "12")  # a plain or executable file, or a link; never a submodule's commit
_TIMEOUT_SECONDS = 60


class _Changed(NamedTuple):
    path: str
    blobs: tuple[str, ...]  # the file's contents before and after the change, as far as each exists


class GitChangeSource:
    def __init__(self, zone_map: ZoneMap, root: str, *, git: str = "git", environ: Mapping[str, str] | None = None,
                 max_bytes: int = DEFAULT_MAX_BYTES, timeout_seconds: int = _TIMEOUT_SECONDS) -> None:
        self._zone_map = zone_map
        self._root = os.path.realpath(root)
        self._timeout_seconds = timeout_seconds
        self._git_program = git
        source = os.environ if environ is None else environ
        self._env = {key: value for key, value in source.items() if not key.startswith("GIT_")}
        self._env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
        self._max_bytes = max_bytes

    def read_change(self, repo: str, staged: bool) -> ZonedText:
        if not os.path.isdir(repo):
            raise Refusal(RefusalCode.NOT_A_REPO, "there is no folder at that path")
        found = self._run(repo, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
        lines = found.decode("utf-8", "replace").splitlines() if found is not None else []
        if len(lines) != 2:
            raise Refusal(RefusalCode.NOT_A_REPO, "that folder is not inside a git repository")
        top, git_dir = (os.path.realpath(line) for line in lines)
        zone = self._zone_map.zone_for_repo(Path(top).parts, Path(git_dir).parts)
        if staged:
            span: tuple[str, ...] = ("--staged",)
        else:
            base = self._run(top, "merge-base", "HEAD", BASE_BRANCH)
            if not base or not base.strip():
                raise Refusal(RefusalCode.NO_BASE, "the repository has no branch named main that this branch shares history with")
            span = (base.decode("ascii", "replace").strip(), "HEAD")
        files = self._changed_files(top, span)
        zone = self._zone_of_files(top, zone, files)
        text = self._read_change_text(top, "diff", *_DIFF, *span, "--")
        if self._changed_files(top, span) != files:
            raise Refusal(RefusalCode.UNREADABLE, "the change changed while it was read; run it again")
        if not text.strip():
            why = "nothing is staged" if staged else "no commits on this branch since main"
            raise Refusal(RefusalCode.NO_CHANGE, f"there is no change to review ({why})")
        return ZonedText(zone=zone, text=text)

    def _changed_files(self, top: str, span: tuple[str, ...]) -> list[_Changed]:
        data = self._read_whole(top, "diff", *_DIFF, *_LIST, *span, "--")
        fields = data.split(b"\0")[:-1]  # ":mode mode blob blob status", then the path, for each file
        changed = []
        for about, name in zip(fields[::2], fields[1::2]):
            before_mode, after_mode, before, after, _ = about.decode("ascii", "replace").lstrip(":").split()
            blobs = tuple(blob for mode, blob in ((before_mode, before), (after_mode, after)) if mode.startswith(_FILE_MODES))
            try:
                changed.append(_Changed(name.decode("utf-8"), blobs))
            except UnicodeDecodeError:
                raise Refusal(RefusalCode.UNREADABLE, "a changed file's name is not UTF-8 text") from None
        return changed

    def _zone_of_files(self, top: str, repo_zone: Zone, files: list[_Changed]) -> Zone:
        """The strictest zone of the repository and every file in its change, or a Refusal. Every path is checked
        before any file is read."""
        zone = repo_zone
        for changed in files:
            path = os.path.join(top, changed.path)
            zone = Zone.strictest(zone, self._zone_map.zone_for_changed_file(
                Path(path).parts, parts_below(path, self._root), repo_zone))
        for changed in files:
            for blob in changed.blobs:
                zone = with_front_matter(zone, self._read_head(top, blob))
        return zone

    def _read_head(self, top: str, blob: str) -> str:
        """A file as git holds it, as far as the size limit, which is enough to find its front matter."""
        data, more = self._read_bounded(top, "cat-file", "blob", blob)
        text = data.decode("utf-8-sig", "replace")
        if not more:
            return text
        whole = text[: text.rfind("\n") + 1]  # whole lines only, so a cut line is never read as something else
        if whole.strip():
            return whole
        if "---".startswith(text.strip()[:3]):  # blank so far, or the start of a fence
            raise Refusal(RefusalCode.FRONT_MATTER_RESTRICTED,
                          "a changed file's front matter cannot be told within the size limit, so it is doubtful")
        return text

    def _command(self, cwd: str, *args: str) -> list[str]:
        return [self._git_program, "-C", cwd, *_SAFE, *args]

    def _timed_out(self) -> Refusal:
        return Refusal(RefusalCode.UNREADABLE, f"git took longer than {self._timeout_seconds} seconds, so it was stopped")

    def _run(self, cwd: str, *args: str) -> bytes | None:
        """A short git query: its output, or None when git reports a failure."""
        try:
            done = subprocess.run(self._command(cwd, *args), env=self._env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=self._timeout_seconds, check=False)
        except subprocess.TimeoutExpired:
            raise self._timed_out() from None
        except OSError:
            raise Refusal(RefusalCode.UNREADABLE, "git cannot be run") from None
        return done.stdout if done.returncode == 0 else None

    def _read_bounded(self, cwd: str, *args: str) -> tuple[bytes, bool]:
        """A git output, read no further than the size limit: the bytes, and whether there was more."""
        try:
            process = subprocess.Popen(self._command(cwd, *args), env=self._env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            raise Refusal(RefusalCode.UNREADABLE, "git cannot be run") from None
        expired = threading.Event()

        def stop() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(self._timeout_seconds, stop)
        timer.start()
        try:
            assert process.stdout is not None
            data = process.stdout.read(self._max_bytes + 1)
            more = len(data) > self._max_bytes
            if more:
                process.kill()
        finally:
            timer.cancel()
            if process.stdout is not None:
                process.stdout.close()
            returncode = process.wait()
        if not more and returncode != 0:
            if expired.is_set():
                raise self._timed_out()
            raise Refusal(RefusalCode.UNREADABLE, "git could not read the change")
        return data[: self._max_bytes], more

    def _read_whole(self, cwd: str, *args: str) -> bytes:
        data, more = self._read_bounded(cwd, *args)
        if more:
            raise Refusal(RefusalCode.TOO_LARGE, f"the change is over {self._max_bytes} bytes")
        return data

    def _read_change_text(self, cwd: str, *args: str) -> str:
        """The diff, within the size limit, then checked as UTF-8 text."""
        try:
            return self._read_whole(cwd, *args).decode("utf-8")
        except UnicodeDecodeError:
            raise Refusal(RefusalCode.UNREADABLE, "the change is not UTF-8 text") from None
