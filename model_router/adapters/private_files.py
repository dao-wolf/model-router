"""Shared rules for the files the router keeps: outside the repository, private to the user."""
from __future__ import annotations

import os
from pathlib import Path

from model_router.domain.zones import Refusal, RefusalCode

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def refuse_inside_repo(path: Path | str, code: RefusalCode, what: str, repo: Path | str = REPO_ROOT) -> Path:
    """Logs, keys and state never live in the repository, so they can never be committed."""
    resolved = Path(os.path.realpath(path))
    repo_resolved = Path(os.path.realpath(repo))
    if resolved == repo_resolved or repo_resolved in resolved.parents:
        raise Refusal(code, f"the {what} must be outside the repository")
    return Path(path)


def make_private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
