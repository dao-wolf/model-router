"""The zone check's one product: a PermittedAssignment. Only `permit` is meant to make one. That is a convention, guarded by a runtime check of a private key and by a test that no other module builds one or touches the key: it is not a lock, because code in the same process could still import the key."""
from __future__ import annotations

from dataclasses import dataclass, field

from model_router.domain.models import Destination, Effort, ModelId
from model_router.domain.routing import TEXT_END, Assignment
from model_router.domain.trial_texts import TRIAL_TEXTS
from model_router.domain.zones import DenyListScreen, PastedText, Refusal, RefusalCode, TrialText, Zone, ZonedText

_KEY = object()  # only `permit` holds it


@dataclass(frozen=True)
class PermittedAssignment:
    assignment: Assignment
    destination: Destination
    zone: Zone
    _key: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._key is not _KEY:
            raise TypeError("only the zone check can make a PermittedAssignment")

    @property
    def prompt(self) -> str:
        return self.assignment.task.prompt()

    @property
    def model(self) -> ModelId:
        return self.assignment.model

    @property
    def effort(self) -> Effort:
        return self.assignment.effort


def _zone_of(source: object) -> Zone:
    if isinstance(source, ZonedText):
        return source.zone
    if isinstance(source, TrialText):
        if TRIAL_TEXTS.get(source.name) == source.text:
            return Zone.PUBLIC  # made up by this router
        raise Refusal(RefusalCode.NO_ZONE, "not one of the router's own trial texts")
    if isinstance(source, PastedText):
        raise Refusal(RefusalCode.NO_ZONE, "pasted text has no zone")
    raise Refusal(RefusalCode.UNKNOWN_SOURCE, "the source is of an unknown kind")


def _count(answer: object, check: str) -> int:
    if type(answer) is not int or answer < 0:
        raise Refusal(RefusalCode.NO_DENY_LIST, f"the {check} check gave no usable answer")
    return answer


# What is screened: how to name it when nothing can screen it, how to name it in a refusal, and what did not happen.
_SCREENED = {
    "text": ("internal text", "the text", "it was not sent"),
    "purpose": ("a purpose", "the purpose", "nothing was sent"),
}


def screen_text(text: str, screen: DenyListScreen | None, what: str = "text") -> None:
    """Refuse unless `text` holds no key or token shape and none of the user's private deny-list terms. The secret
    check comes first: it needs no list. Used for internal text before it goes, and for a run's purpose before it is
    logged. A refusal gives a count, never what matched."""
    unscreened, subject, effect = _SCREENED[what]
    if screen is None:
        raise Refusal(RefusalCode.NO_DENY_LIST, f"{unscreened} is checked against your private deny-list first, and none is set up")
    shapes = _count(screen.secrets(text), "secret")
    if shapes:
        kind = "shape" if shapes == 1 else "shapes"
        raise Refusal(RefusalCode.SECRET_FOUND, f"{subject} holds {shapes} key or token {kind}, so {effect}")
    found = _count(screen.hits(text), "deny-list")
    if found:
        terms = "term" if found == 1 else "terms"
        raise Refusal(RefusalCode.DENY_LIST_HIT, f"{subject} holds {found} {terms} from your private deny-list, so {effect}")


_DIFF_PREFIXES = ("+", "-")  # a diff's one-character line prefix; its third, a space, goes with the surrounding spaces


def _reads_as_end_marker(line: str) -> bool:
    """A line reads as the end marker once surrounding spaces are removed, or once a diff's prefix and then surrounding
    spaces are removed. So a diff, or a patch file, cannot close the prompt's frame with a committed marker line."""
    return line.strip() == TEXT_END or (line[:1] in _DIFF_PREFIXES and line[1:].strip() == TEXT_END)


def permit(assignment: Assignment, destination: Destination, screen: DenyListScreen | None = None) -> PermittedAssignment:
    """Deny by default: public text may go; internal text only where the destination allows it and the `screen` finds
    no key or token shape and no deny-list term; restricted text never."""
    if not isinstance(destination, Destination):
        raise Refusal(RefusalCode.UNKNOWN_DESTINATION, "the destination is not a known kind")
    zone = _zone_of(assignment.task.source)
    if zone is Zone.RESTRICTED:
        raise Refusal(RefusalCode.RESTRICTED_ZONE, "restricted text never goes to an outside model")
    if zone is Zone.INTERNAL and not destination.allows_internal:
        raise Refusal(RefusalCode.INTERNAL_NOT_ALLOWED, "this destination does not take internal text")
    source = assignment.task.source
    if not isinstance(source, TrialText) and any(_reads_as_end_marker(line) for line in source.text.splitlines()):
        # A line that reads as the end marker would close the prompt's frame early, and what follows it would read
        # as instructions. Refused, not rewritten: the text must reach the model as it is, or not at all.
        raise Refusal(RefusalCode.END_MARKER_IN_TEXT,
                      f"the text holds a line that reads as the end marker ({TEXT_END}), so the prompt would close early; nothing was sent")
    if zone is Zone.INTERNAL:
        screen_text(assignment.task.prompt(), screen)
    return PermittedAssignment(assignment, destination, zone, _KEY)
