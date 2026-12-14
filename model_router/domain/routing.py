"""Routing context: tasks, policies, assignments and the life of one run."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from model_router.domain.models import Effort, ModelId
from model_router.domain.outcome import Outcome
from model_router.domain.zones import PastedText, Refusal, RefusalCode, TrialText, ZonedText


@dataclass(frozen=True)
class UseCase:
    """A named kind of work. A new use case is mostly data."""

    name: str
    instruction: str


CODE_REVIEW = UseCase(
    name="code-review",
    instruction=(
        "Review the text between the markers as a code reviewer. List each defect you find on its own "
        "numbered line: where it is, what is wrong, and why it matters. Add nothing else."
    ),
)

# The check types (ADR revision 11): use cases whose instructions are kept as files, so a second model can be given the same words.
CHECK_TYPES = ("adversarial-check", "design-review", "red-team", "six-hats", "threat-model")

# The lines that frame the text in every prompt, after the instruction and a blank line.
TEXT_BEGIN = "--- BEGIN TEXT ---"
TEXT_END = "--- END TEXT ---"


@dataclass(frozen=True)
class Task:
    """A text plus a use case, to be sent to one or more models."""

    use_case: UseCase
    source: ZonedText | TrialText | PastedText

    def prompt(self) -> str:
        text = self.source.text
        if isinstance(self.source, TrialText):
            return text
        return f"{self.use_case.instruction}\n\n{TEXT_BEGIN}\n{text}\n{TEXT_END}"


@dataclass(frozen=True)
class Assignment:
    """One task given to one model, at one effort level."""

    task: Task
    model: ModelId
    effort: Effort = Effort.MEDIUM


@dataclass(frozen=True)
class Primary:
    """One named model. Slice 1 has no fallback: a failure stops and reports."""

    model: ModelId
    fallback: tuple[ModelId, ...] = ()
    effort: Effort = Effort.MEDIUM
    name: str = field(default="primary", init=False)

    def __post_init__(self) -> None:
        if self.fallback:
            raise Refusal(RefusalCode.BAD_POLICY, "a fallback list waits for a later slice")

    def assign(self, task: Task) -> tuple[Assignment, ...]:
        return (Assignment(task=task, model=self.model, effort=self.effort),)


class RunAlreadyEnded(Exception):
    pass


_REASON = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")


@dataclass
class Run:
    """One task's journey through the router, from check to its single outcome."""

    run_id: str
    task: Task | None
    outcome: Outcome | None = None
    reason_code: str = ""
    purpose: str = ""  # the user's label for the run, set only once it has passed the screens

    def end(self, outcome: Outcome, reason_code: str = "") -> None:
        if not isinstance(outcome, Outcome):
            raise TypeError("a run ends in an Outcome from the closed list")
        if reason_code and not _REASON.fullmatch(reason_code):
            raise ValueError("a reason code is a short plain code, never text")
        if self.outcome is not None:
            raise RunAlreadyEnded(self.run_id)
        self.outcome = outcome
        self.reason_code = reason_code
