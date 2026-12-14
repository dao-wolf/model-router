"""The zone check's one product: a PermittedAssignment. Only `permit` is meant to make one. That is a convention, guarded by a runtime check of a private key and by a test that no other module builds one or touches the key: it is not a lock, because code in the same process could still import the key."""
from __future__ import annotations

from dataclasses import dataclass, field

from model_router.domain.models import Destination, Effort, ModelId
from model_router.domain.routing import Assignment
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


def _screen(prompt: str, screen: DenyListScreen | None) -> None:
    """Internal text goes only after the user's private deny-list finds none of its terms in what would be sent."""
    if screen is None:
        raise Refusal(RefusalCode.NO_DENY_LIST, "internal text is checked against your private deny-list first, and none is set up")
    found = screen.hits(prompt)
    if type(found) is not int or found < 0:
        raise Refusal(RefusalCode.NO_DENY_LIST, "the deny-list check gave no usable answer")
    if found:
        terms = "term" if found == 1 else "terms"
        raise Refusal(RefusalCode.DENY_LIST_HIT, f"the text holds {found} {terms} from your private deny-list, so it was not sent")


def permit(assignment: Assignment, destination: Destination, screen: DenyListScreen | None = None) -> PermittedAssignment:
    """Deny by default: public text may go; internal text only where the destination allows it and the deny-list
    `screen` finds nothing; restricted text never."""
    if not isinstance(destination, Destination):
        raise Refusal(RefusalCode.UNKNOWN_DESTINATION, "the destination is not a known kind")
    zone = _zone_of(assignment.task.source)
    if zone is Zone.RESTRICTED:
        raise Refusal(RefusalCode.RESTRICTED_ZONE, "restricted text never goes to an outside model")
    if zone is Zone.INTERNAL:
        if not destination.allows_internal:
            raise Refusal(RefusalCode.INTERNAL_NOT_ALLOWED, "this destination does not take internal text")
        _screen(assignment.task.prompt(), screen)
    return PermittedAssignment(assignment, destination, zone, _KEY)
