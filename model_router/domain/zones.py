"""Data zones context: whether a text may go to a destination.

Deny by default. Nothing here names a vendor, a notes tool or a real path. The
zone map is data passed in by configuration (ADR decisions 5 and 10).
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Protocol, Sequence


class Zone(Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    RESTRICTED = "restricted"

    @property
    def strictness(self) -> int:
        return {Zone.PUBLIC: 0, Zone.INTERNAL: 1, Zone.RESTRICTED: 2}[self]

    @staticmethod
    def strictest(*zones: "Zone") -> "Zone":
        """The strictest of the zones. Nothing to compare means restricted."""
        if not zones:
            return Zone.RESTRICTED
        return max(zones, key=lambda zone: zone.strictness)


class RefusalCode(Enum):
    """Why a text may not go. A closed list, so logs and tests can name each case."""

    RESTRICTED_ZONE = "restricted-zone"
    INTERNAL_NOT_ALLOWED = "internal-not-allowed"
    UNMAPPED_FOLDER = "unmapped-folder"
    EXCLUDED_FOLDER = "excluded-folder"
    HELD_BACK_NAME = "held-back-name"
    FRONT_MATTER_RESTRICTED = "front-matter-restricted"
    OUTSIDE_ROOT = "outside-root"
    UNREADABLE = "unreadable"
    NO_FILE = "no-file"
    TOO_LARGE = "too-large"
    ZONE_MAP_UNAVAILABLE = "zone-map-unavailable"
    ZONE_MAP_VERSION = "zone-map-version"
    ZONE_MAP_INVALID = "zone-map-invalid"
    NO_ZONE = "no-zone"
    UNKNOWN_SOURCE = "unknown-source"
    UNKNOWN_DESTINATION = "unknown-destination"
    MODEL_NOT_ALLOWED = "model-not-allowed"
    MODEL_NOT_OFFERED = "model-not-offered-by-runner"
    EFFORT_NOT_OFFERED = "effort-not-offered"
    TOOLS_CANNOT_BE_OFF = "tools-cannot-be-turned-off"
    TOO_LONG_FOR_RUNNER = "too-long-for-runner"
    NOT_ATTENDED = "not-attended"
    LOG_UNWRITABLE = "log-unwritable"
    BAD_POLICY = "bad-policy"
    CONFIG_INVALID = "config-invalid"
    DENY_LIST_HIT = "deny-list-hit"
    SECRET_FOUND = "secret-found"
    NO_DENY_LIST = "no-deny-list"
    END_MARKER_IN_TEXT = "end-marker-in-text"


class Refusal(Exception):
    """The decision that a task may not go. Ends the task before any call."""

    def __init__(self, code: RefusalCode, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code.value}: {detail}" if detail else code.value)


def fold(text: str) -> str:
    """Compare names the way a case-insensitive disk does: composed, case-folded."""
    composed = unicodedata.normalize("NFC", text)
    return unicodedata.normalize("NFC", composed.casefold())


def _invalid(detail: str) -> Refusal:
    return Refusal(RefusalCode.ZONE_MAP_INVALID, detail)


def _folder_parts(name: object) -> tuple[str, ...]:
    if not isinstance(name, str) or not name or "\\" in name:
        raise _invalid("folder names must be plain relative text")
    parts = tuple(name.split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise _invalid("folder names must be plain relative text")
    return tuple(fold(part) for part in parts)


def _string_list(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _invalid(f"{what} must be a list of text")
    return list(value)


@dataclass(frozen=True)
class ZoneMap:
    """The configured table from folders to zones, with excluded folders and held-back names."""

    folders: Mapping[tuple[str, ...], Zone]
    excluded: tuple[tuple[str, ...], ...]
    held_back: tuple[str, ...]

    VERSION = 1
    _KEYS = frozenset({"version", "folders", "excluded_folders", "held_back_names"})

    @classmethod
    def from_dict(cls, data: object) -> "ZoneMap":
        if not isinstance(data, dict):
            raise _invalid("the zone map must be an object")
        version = data.get("version")
        if isinstance(version, bool) or not isinstance(version, int):
            raise _invalid("the zone map has no integer version")
        if version != cls.VERSION:
            raise Refusal(RefusalCode.ZONE_MAP_VERSION, f"version {version} is not understood")
        if set(data) - cls._KEYS:
            raise _invalid("the zone map has keys this version does not know")
        raw_folders = data.get("folders")
        if not isinstance(raw_folders, dict) or not raw_folders:
            raise _invalid("folders must be a non-empty object")
        folders: dict[tuple[str, ...], Zone] = {}
        for name, zone_name in raw_folders.items():
            try:
                zone = Zone(zone_name)
            except ValueError:
                raise _invalid("a folder has an unknown zone") from None
            folders[_folder_parts(name)] = zone
        excluded = tuple(_folder_parts(name) for name in _string_list(data.get("excluded_folders", []), "excluded_folders"))
        held_back = tuple(fold(name) for name in _string_list(data.get("held_back_names", []), "held_back_names"))
        if any(not name for name in held_back):
            raise _invalid("a held-back name is empty")
        if set(folders) & set(excluded):
            raise _invalid("a folder is both mapped and excluded")
        return cls(folders=folders, excluded=excluded, held_back=held_back)

    def zone_for(self, parts: Sequence[str]) -> Zone:
        """The zone of a path given as its parts below the root, or a Refusal."""
        if not parts:
            raise Refusal(RefusalCode.UNMAPPED_FOLDER, "no path")
        if any(part in ("", ".", "..") for part in parts):
            raise Refusal(RefusalCode.OUTSIDE_ROOT, "the path has a . or .. part")
        folded = tuple(fold(part) for part in parts)
        if any(name in part for part in folded for name in self.held_back):
            raise Refusal(RefusalCode.HELD_BACK_NAME, "a held-back name is in the path")
        if any(folded[: len(folder)] == folder for folder in self.excluded):
            raise Refusal(RefusalCode.EXCLUDED_FOLDER, "the path is in an excluded folder")
        directories = folded[:-1]
        best: tuple[str, ...] | None = None
        for folder in self.folders:
            if directories[: len(folder)] == folder and (best is None or len(folder) > len(best)):
                best = folder
        if best is None:
            raise Refusal(RefusalCode.UNMAPPED_FOLDER, "the folder is not in the zone map")
        return self.folders[best]


_FRONT_MATTER_FENCE = "---"


def front_matter_zone(text: str) -> Zone | None:
    """The zone a text's front matter asks for. Only the `zone:` key is read; any doubt means restricted."""
    lines = text.lstrip("\ufeff").splitlines()
    first = next((line for line in lines if line.strip()), None)
    if first is None or first.strip() != _FRONT_MATTER_FENCE:
        return None
    if lines[0].rstrip() != _FRONT_MATTER_FENCE:
        return Zone.RESTRICTED  # front matter after blank lines: not where it belongs
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].rstrip() == _FRONT_MATTER_FENCE)
    except StopIteration:
        return Zone.RESTRICTED  # never closed
    values = []
    for line in lines[1:end]:
        key, separator, value = line.partition(":")
        if separator and key.strip().casefold() == "zone":
            values.append(value.strip())
    if not values:
        return None
    if len(values) > 1:
        return Zone.RESTRICTED
    value = values[0]
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    try:
        return Zone(value.strip().casefold())
    except ValueError:
        return Zone.RESTRICTED


@dataclass(frozen=True)
class ZonedText:
    """A text read from a source, with the zone the zone map and its front matter give it."""

    zone: Zone
    text: str

    @classmethod
    def from_replies(cls, replies: Sequence["_HasZone"], text: str) -> "ZonedText":
        """A text built from model replies takes the strictest zone of its parts (invariant 11)."""
        return cls(zone=Zone.strictest(*(reply.zone for reply in replies)), text=text)


class _HasZone(Protocol):
    zone: Zone


@dataclass(frozen=True)
class TrialText:
    """One of the router's own made-up trial texts. It has no zone, and is allowed by name."""

    name: str
    text: str


@dataclass(frozen=True)
class PastedText:
    """Text with no known origin. Pasted text has no zone, so outside models refuse it."""

    text: str


class DenyListScreen(Protocol):
    """Port: the privacy checks an internal text must pass before it goes. Each answer is a count, never what matched:
    nothing found is returned, shown or logged."""

    def hits(self, text: str) -> int:
        """How many terms of the user's private deny-list the text holds. Raises Refusal(NO_DENY_LIST) when there is
        no list it can use."""
        ...

    def secrets(self, text: str) -> int:
        """How many key or token shapes the text holds, as the privacy gate finds them. Needs no deny-list."""
        ...


class ZoneSource(Protocol):
    """Port: read a file and say which zone it is in, from one read, so a file cannot change between the two."""

    def read_zoned(self, path: str) -> ZonedText:
        """Return the text and its zone, or raise Refusal."""
        ...
