"""Shared test helpers: a made-up notes tree built from the made-up zone map fixture."""
import json
import pathlib
import tempfile

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
ZONE_MAP_FIXTURE = FIXTURES / "zone-map.example.json"


def fixture_zone_map_dict():
    return json.loads(ZONE_MAP_FIXTURE.read_text(encoding="utf-8"))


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
