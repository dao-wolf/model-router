"""Adapter for the ChangeSource port: reads a repository's change with git, where the repository is.

The zone comes only from the zone map's `repos`, matched on the resolved paths git reports, and it is decided before
any change is read. The repository's own settings may name programs for git to run (an external diff, a text
converter, a file-system monitor); none of them is run. Nor is anything read from a submodule, whose `.git` file can
point at any repository on the disk. Git variables in the caller's environment are dropped, so they cannot point git at
another repository. File names come through as the letters they are, so the deny-list screen sees them; git still
quotes control characters.
"""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Mapping

from model_router.adapters.zone_files import DEFAULT_MAX_BYTES
from model_router.domain.zones import Refusal, RefusalCode, ZonedText, ZoneMap

BASE_BRANCH = "refs/heads/main"  # the full name, so a tag called main is never taken for the branch
_SAFE = ("--no-pager", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false", "-c", "diff.submodule=short")
_DIFF = ("--no-color", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all")
_TIMEOUT_SECONDS = 60


class GitChangeSource:
    def __init__(self, zone_map: ZoneMap, *, git: str = "git", environ: Mapping[str, str] | None = None,
                 max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._zone_map = zone_map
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
            args: tuple[str, ...] = ("diff", "--staged", *_DIFF)
        else:
            base = self._run(top, "merge-base", "HEAD", BASE_BRANCH)
            if not base or not base.strip():
                raise Refusal(RefusalCode.NO_BASE, "the repository has no branch named main that this branch shares history with")
            args = ("diff", *_DIFF, base.decode("ascii", "replace").strip(), "HEAD")
        text = self._read_bounded(top, *args, "--")
        if not text.strip():
            why = "nothing is staged" if staged else "no commits on this branch since main"
            raise Refusal(RefusalCode.NO_CHANGE, f"there is no change to review ({why})")
        return ZonedText(zone=zone, text=text)

    def _command(self, cwd: str, *args: str) -> list[str]:
        return [self._git_program, "-C", cwd, *_SAFE, *args]

    def _run(self, cwd: str, *args: str) -> bytes | None:
        """A short git query: its output, or None when git reports a failure."""
        try:
            done = subprocess.run(self._command(cwd, *args), env=self._env, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=_TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise Refusal(RefusalCode.UNREADABLE, "git cannot be run") from None
        return done.stdout if done.returncode == 0 else None

    def _read_bounded(self, cwd: str, *args: str) -> str:
        """The diff, read no further than the size limit, then checked as UTF-8 text."""
        try:
            process = subprocess.Popen(self._command(cwd, *args), env=self._env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            raise Refusal(RefusalCode.UNREADABLE, "git cannot be run") from None
        timer = threading.Timer(_TIMEOUT_SECONDS, process.kill)
        timer.start()
        try:
            assert process.stdout is not None
            data = process.stdout.read(self._max_bytes + 1)
            if len(data) > self._max_bytes:
                process.kill()
        finally:
            timer.cancel()
            if process.stdout is not None:
                process.stdout.close()
            returncode = process.wait()
        if len(data) > self._max_bytes:
            raise Refusal(RefusalCode.TOO_LARGE, f"the change is over {self._max_bytes} bytes")
        if returncode != 0:
            raise Refusal(RefusalCode.UNREADABLE, "git could not read the change")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise Refusal(RefusalCode.UNREADABLE, "the change is not UTF-8 text") from None
