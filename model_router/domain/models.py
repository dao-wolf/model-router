"""Model access context: one call to one model, with its tools off.

No vendor, harness or model name lives here. Each adapter supplies its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Mapping, Protocol, runtime_checkable

from model_router.domain.outcome import FAILURES_FROM_A_RUNNER, Outcome
from model_router.domain.zones import Refusal, RefusalCode, Zone

if TYPE_CHECKING:
    from model_router.domain.permit import PermittedAssignment

_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


@dataclass(frozen=True)
class ModelId:
    """The name of one model, as its runner accepts it. Plain text only, so it can never act as a flag."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _MODEL_ID.fullmatch(self.value):
            raise ValueError("a model id is 1 to 64 lower-case letters, digits, dots, dashes or underscores")


class Effort(Enum):
    """How hard a model is asked to think. A closed list; each runner says which levels each of its models has."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


class DataUse(Enum):
    TRAINS = "trains"
    DOES_NOT_TRAIN = "does-not-train"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Destination:
    """Where a call goes: vendor, plan, whether the plan trains on input, and whether internal text may go."""

    vendor: str
    plan: str
    data_use: DataUse
    allows_internal: bool = False


class ToolsOffGuarantee(Enum):
    NONE = "none"
    DENIED_AND_VOIDED = "denied-and-voided"  # tools are listed but every use is denied; any other use voids the reply
    REMOVED = "removed"  # the runner is started without tools


@dataclass(frozen=True)
class RunnerCapabilities:
    """What one runner can do."""

    runner_id: str
    models: Mapping[ModelId, frozenset[Effort]]  # each model with the effort levels it has
    tools_off: ToolsOffGuarantee
    tested_versions: frozenset[str]
    max_input_chars: int

    @property
    def can_turn_all_tools_off(self) -> bool:
        return self.tools_off is not ToolsOffGuarantee.NONE


@dataclass(frozen=True)
class AllowedModels:
    """The models the router may use at all. An empty list allows none."""

    models: frozenset[ModelId]

    def permits(self, model: ModelId) -> bool:
        return model in self.models


def check_offered(model: ModelId, effort: Effort, capabilities: RunnerCapabilities) -> None:
    """Refuse a model, or an effort level, that the runner does not have, and say what it does have."""
    if model not in capabilities.models:
        offered = ", ".join(sorted(offer.value for offer in capabilities.models))
        raise Refusal(RefusalCode.MODEL_NOT_OFFERED, f"the runner does not offer this model (it offers {offered})")
    levels = capabilities.models[model]
    if effort not in levels:
        offered = ", ".join(level.value for level in Effort if level in levels)
        raise Refusal(RefusalCode.EFFORT_NOT_OFFERED, f"this model has no {effort.value} effort (it has {offered})")


def check_dispatch(
    model: ModelId, effort: Effort, prompt_chars: int, allowed: AllowedModels, capabilities: RunnerCapabilities
) -> None:
    """Refuse, before any call, a model or request outside what the router and its runner allow (invariant 8)."""
    check_offered(model, effort, capabilities)
    if not allowed.permits(model):
        raise Refusal(RefusalCode.MODEL_NOT_ALLOWED, "the model is not on the allowed list")
    if not capabilities.can_turn_all_tools_off:
        raise Refusal(RefusalCode.TOOLS_CANNOT_BE_OFF, "the runner cannot turn its tools off")
    if prompt_chars > capabilities.max_input_chars:
        raise Refusal(RefusalCode.TOO_LONG_FOR_RUNNER, f"over {capabilities.max_input_chars} characters")


def _count(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("a token count is a whole number of zero or more, or unknown")
    return value


@dataclass(frozen=True)
class Usage:
    """Tokens a call used, as the runner reports them, or unknown."""

    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None

    def __post_init__(self) -> None:
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            _count(getattr(self, name))

    @classmethod
    def unknown(cls) -> "Usage":
        return cls(None, None, None)

    @property
    def is_unknown(self) -> bool:
        return self.input_tokens is None and self.output_tokens is None and self.total_tokens is None

    def as_record(self) -> dict[str, int | str]:
        return {
            "input_tokens": "unknown" if self.input_tokens is None else self.input_tokens,
            "output_tokens": "unknown" if self.output_tokens is None else self.output_tokens,
            "total_tokens": "unknown" if self.total_tokens is None else self.total_tokens,
        }


@dataclass(frozen=True)
class ModelReply:
    """What a model sent back. It carries the zone of its task (invariant 11)."""

    text: str
    zone: Zone
    model: ModelId
    usage: Usage
    tools_off_proof: str
    denied_tool_attempts: int = 0
    duration_seconds: float | None = None


class ModelFailure(Exception):
    """A call that did not give a usable reply. A void reply is discarded: it carries no text."""

    def __init__(self, outcome: Outcome, reason_code: str = "") -> None:
        if outcome not in FAILURES_FROM_A_RUNNER:
            raise ValueError(f"a runner cannot report {outcome}")
        self.outcome = outcome
        self.reason_code = reason_code
        super().__init__(f"{outcome.value}: {reason_code}" if reason_code else outcome.value)


@runtime_checkable
class ModelPort(Protocol):
    """Port owned by the use cases. One adapter per runner; routing never names a vendor."""

    destination: "Destination"
    capabilities: RunnerCapabilities

    def installed_version(self) -> str | None:
        """The version of the runner now installed, or None if it is not there."""
        ...

    def prepare(self) -> None:
        """Make the runner's safe set-up ready (for example its tools-off files). Safe to repeat."""
        ...

    def run(self, permitted: "PermittedAssignment") -> ModelReply:
        """One call. Return a reply, or raise ModelFailure."""
        ...
