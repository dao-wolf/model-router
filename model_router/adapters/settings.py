"""Where the router keeps its configuration and state: outside the repository, chosen by environment variables."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from model_router.domain.models import AllowedModels, ModelId
from model_router.domain.zones import Refusal, RefusalCode


def config_dir(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("MR_CONFIG_DIR") or Path(environ.get("HOME", "~")).expanduser() / ".config" / "model-router")


def state_dir(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("MR_STATE_DIR") or Path(environ.get("HOME", "~")).expanduser() / ".local" / "state" / "model-router")


def load_allowed_models(path: Path, default: AllowedModels) -> AllowedModels:
    """The allowed-models file: {"version": 1, "models": [...]}. No file means the default; a bad file refuses."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError:
        raise Refusal(RefusalCode.CONFIG_INVALID, "the allowed-models file cannot be read") from None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("version") != 1 or set(data) != {"version", "models"}:
            raise ValueError
        names = data["models"]
        if not isinstance(names, list):
            raise ValueError
        return AllowedModels(frozenset(ModelId(name) for name in names))
    except (ValueError, TypeError):
        raise Refusal(RefusalCode.CONFIG_INVALID, "the allowed-models file is not understood") from None


@dataclass(frozen=True)
class InternalTextSetting:
    """Which runners may take internal text, and the deny-list that screens it first. The default: no runner."""

    runners: frozenset[str] = frozenset()
    denylist: Path | None = None  # None: where the privacy gate looks


_INTERNAL_KEYS = {"version", "runners", "denylist"}


def load_internal_text(path: Path) -> InternalTextSetting:
    """The internal-text file: {"version": 1, "runners": [...], "denylist": "/absolute/path"} ("denylist" optional).
    No file means no runner takes internal text; a file that cannot be read or understood refuses."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return InternalTextSetting()
    except (OSError, UnicodeError):
        raise Refusal(RefusalCode.CONFIG_INVALID, "the internal-text file cannot be read") from None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("version") != 1 or "runners" not in data or not set(data) <= _INTERNAL_KEYS:
            raise ValueError
        runners = data["runners"]
        if not isinstance(runners, list) or not all(isinstance(name, str) and name for name in runners):
            raise ValueError
        denylist = data.get("denylist")
        if denylist is not None:
            if not isinstance(denylist, str) or not denylist.strip():
                raise ValueError
            denylist = Path(denylist).expanduser()
            if not denylist.is_absolute():
                raise ValueError
        return InternalTextSetting(frozenset(runners), denylist)
    except (ValueError, TypeError, RuntimeError):
        raise Refusal(RefusalCode.CONFIG_INVALID, "the internal-text file is not understood") from None
