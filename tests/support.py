"""Shared test helpers: a made-up notes tree built from the made-up zone map fixture."""
import json
import os
import pathlib
import subprocess
import tempfile

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
ZONE_MAP_FIXTURE = FIXTURES / "zone-map.example.json"


def fixture_zone_map_dict():
    return json.loads(ZONE_MAP_FIXTURE.read_text(encoding="utf-8"))


GIT_ENV = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/nonexistent"), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "LC_ALL": "C"}


def git(cwd, *args):
    """Run git to build a made-up repository. Never used by the code under test."""
    return subprocess.run(
        ["git", "-c", "user.name=Example Person", "-c", "user.email=person" + "@" + "example.org", "-c", "commit.gpgsign=false",
         "-c", "init.defaultBranch=main", *args],
        cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True,
    ).stdout


def commit(repo, path, text, message="made-up change"):
    write(pathlib.Path(repo) / path, text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", message)


def made_up_repo(folder, branch_text="line one\nline two BRANCH-CANARY-1001\n"):
    """A made-up repository: main has one commit, then the branch `feature` changes it."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True)
    git(folder, "init", "-q")
    commit(folder, "app.py", "line one\n")
    git(folder, "switch", "-q", "-c", "feature")
    commit(folder, "app.py", branch_text)
    return folder


def write(path, text="made-up text\n", binary=False):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


class NotesTree:
    """A temporary root holding the fixture's folders, and a second place outside the root."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self._tmp.name)
        self.root = base / "root"
        self.outside = base / "outside"
        self.root.mkdir()
        self.outside.mkdir()
        self.base = base

    def cleanup(self):
        self._tmp.cleanup()

    def config_file(self, **changes):
        data = fixture_zone_map_dict()
        data["root"] = str(self.root)
        data.update(changes)
        path = self.base / "zone-map.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path


import io


class FakeTty(io.StringIO):
    """A stream that says it is a terminal, or not."""

    def __init__(self, text="", tty=True):
        super().__init__(text)
        self._tty = tty

    def isatty(self):
        return self._tty
