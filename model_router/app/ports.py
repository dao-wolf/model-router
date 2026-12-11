"""Ports owned by the use cases, beside those the domain defines."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from model_router.domain.readiness import ReadinessStore
from model_router.domain.usage import Clock, Hasher, UsageLog
from model_router.domain.zones import ZoneSource

__all__ = ["Approver", "GoRequest", "ReadinessStore", "Clock", "Hasher", "UsageLog", "ZoneSource", "IdSource"]

IdSource = Callable[[], str]


@dataclass(frozen=True)
class GoRequest:
    """What the user is shown before deciding: where it goes, what zone, how big, under which policy."""

    vendor: str
    plan: str
    data_use: str
    runner_id: str
    model: str
    zone: str
    text_chars: int
    policy: str
    use_case: str


class Approver(Protocol):
    """Port: the user's go. Return True only for a clear yes. Raise Refusal(NOT_ATTENDED) if nobody can be asked."""

    def ask(self, request: GoRequest) -> bool: ...
