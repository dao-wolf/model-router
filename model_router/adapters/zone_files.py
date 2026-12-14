"""Adapter for the ZoneSource port: reads files below a configured root and applies the zone map.

The real zone map lives in a configuration file outside the repository. This module
knows the file system; the rules themselves live in `domain.zones`.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from model_router.domain.zones import (
    Refusal,
    RefusalCode,
    Zone,
    ZonedText,
    ZoneMap,
    fold,
    front_matter_zone,
)

DEFAULT_MAX_BYTES = 2_000_000
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _relative_parts(path: str, root: str) -> tuple[str, ...] | None:
    """The parts of `path` below `root`, compared case-folded, or None if it is not below."""
    path_parts = Path(path).parts
    root_parts = Path(root).parts
    if len(path_parts) <= len(root_parts):
        return None
    if [fold(part) for part in path_parts[: len(root_parts)]] != [fold(part) for part in root_parts]:
        return None
    return path_parts[len(root_parts):]


class FileZoneSource:
    """Reads a file once and classifies it: strictest of folder, front matter and where its links lead."""

    def __init__(self, root: Path | str, zone_map: ZoneMap, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._root = os.path.abspath(root)
        self._zone_map = zone_map
        self._max_bytes = max_bytes

    @property
    def zone_map(self) -> ZoneMap:
        """The zone map this source applies, for the other sources that read under the same configuration."""
        return self._zone_map

    def read_zoned(self, path: str) -> ZonedText:
        try:
            root_real = os.path.realpath(self._root, strict=True)
        except OSError:
            raise Refusal(RefusalCode.ZONE_MAP_UNAVAILABLE, "the configured root is missing") from None
        lexical = os.path.abspath(path)  # collapses `..` without following links
        resolved = os.path.realpath(path)  # follows every link
        # A path must lie inside the root both as written and as resolved.
        lexical_parts = _relative_parts(lexical, self._root) or _relative_parts(lexical, root_real)
        resolved_parts = _relative_parts(resolved, root_real)
        if lexical_parts is None or resolved_parts is None:
            raise Refusal(RefusalCode.OUTSIDE_ROOT, "the path is not inside the configured root")
        zone = Zone.strictest(self._zone_map.zone_for(lexical_parts), self._zone_map.zone_for(resolved_parts))
        text = self._read_text(resolved)
        from_front_matter = front_matter_zone(text)
        if from_front_matter is Zone.RESTRICTED:
            raise Refusal(RefusalCode.FRONT_MATTER_RESTRICTED, "the front matter asks for restricted, or is doubtful")
        if from_front_matter is not None:
            zone = Zone.strictest(zone, from_front_matter)
        return ZonedText(zone=zone, text=text)

    def _read_text(self, resolved: str) -> str:
        try:
            fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW)
        except (FileNotFoundError, NotADirectoryError):
            raise Refusal(RefusalCode.NO_FILE, "there is no file at that path") from None
        except OSError:
            raise Refusal(RefusalCode.UNREADABLE, "the file cannot be opened") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise Refusal(RefusalCode.UNREADABLE, "not a regular file")
            if info.st_nlink > 1:
                raise Refusal(RefusalCode.UNREADABLE, "the file has more than one hard link")
            if info.st_size > self._max_bytes:
                raise Refusal(RefusalCode.TOO_LARGE, f"over {self._max_bytes} bytes")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                data = handle.read(self._max_bytes + 1)
        except OSError:
            raise Refusal(RefusalCode.UNREADABLE, "the file cannot be read") from None
        finally:
            os.close(fd)
        if len(data) > self._max_bytes:
            raise Refusal(RefusalCode.TOO_LARGE, f"over {self._max_bytes} bytes")
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Refusal(RefusalCode.UNREADABLE, "the file is not UTF-8 text") from None


def load_zone_config(path: Path | str, forbidden_inside: Path | str = _REPO_ROOT) -> FileZoneSource:
    """Read the zone configuration file: the zone map plus a `root`. Refuse anything doubtful."""
    config = Path(path)
    resolved = Path(os.path.realpath(config))
    forbidden = Path(os.path.realpath(forbidden_inside))
    if resolved == forbidden or forbidden in resolved.parents:
        raise Refusal(RefusalCode.ZONE_MAP_INVALID, "the configuration file is inside the router's repository")
    try:
        raw = config.read_text(encoding="utf-8")
    except OSError:
        raise Refusal(RefusalCode.ZONE_MAP_UNAVAILABLE, "the zone configuration cannot be read") from None
    except UnicodeDecodeError:
        raise Refusal(RefusalCode.ZONE_MAP_INVALID, "the zone configuration is not UTF-8") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise Refusal(RefusalCode.ZONE_MAP_INVALID, "the zone configuration is not JSON") from None
    if not isinstance(data, dict):
        raise Refusal(RefusalCode.ZONE_MAP_INVALID, "the zone configuration must be an object")
    root = data.pop("root", None)
    zone_map = ZoneMap.from_dict(data, resolve=os.path.realpath)  # a version problem is reported before a root problem
    if not isinstance(root, str) or not os.path.isabs(root):
        raise Refusal(RefusalCode.ZONE_MAP_INVALID, "the zone configuration needs an absolute `root`")
    return FileZoneSource(root, zone_map)
