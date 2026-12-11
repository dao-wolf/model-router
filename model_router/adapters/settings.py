"""Where the router keeps its configuration and state: outside the repository, chosen by environment variables."""
from __future__ import annotations

import json
import os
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
