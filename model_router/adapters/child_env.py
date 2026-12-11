"""The environment a runner's child process gets: built from an allowlist, never from the parent."""
from __future__ import annotations

import re
from typing import Iterable, Mapping

ALWAYS_ALLOWED = ("PATH", "HOME", "LANG", "TERM")
_LOOKS_LIKE_A_CREDENTIAL = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE)", re.IGNORECASE)


def build_child_env(parent: Mapping[str, str], extra_allowed: Iterable[str]) -> dict[str, str]:
    """Copy only the allowed names. A name that looks like a credential can never be allowed."""
    extra = tuple(extra_allowed)
    for name in extra:
        if _LOOKS_LIKE_A_CREDENTIAL.search(name):
            raise ValueError(f"{name} looks like a credential and cannot be passed to a runner")
    return {name: parent[name] for name in (*ALWAYS_ALLOWED, *extra) if name in parent}
