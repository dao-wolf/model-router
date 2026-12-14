"""The zone check that stands between a task and any model: only it can make a PermittedAssignment."""
import pathlib
import re
import unittest

from model_router.domain.models import DataUse, Destination, ModelId
from model_router.domain.permit import PermittedAssignment, permit
from model_router.domain.routing import CODE_REVIEW, Assignment, Task
from model_router.domain.trial_texts import TRIAL_TEXTS
from model_router.domain.zones import PastedText, Refusal, RefusalCode, TrialText, Zone, ZonedText
from tests.fakes import FakeScreen

MODEL = ModelId("example-model-medium")
DESTINATION = Destination(vendor="example-vendor", plan="example-plan", data_use=DataUse.UNKNOWN)
INTERNAL_OK = Destination(vendor="example-vendor", plan="example-plan", data_use=DataUse.DOES_NOT_TRAIN, allows_internal=True)


def assignment(source):
    return Assignment(task=Task(use_case=CODE_REVIEW, source=source), model=MODEL)


def refusal(source, destination=DESTINATION, screen=None):
    with_error = None
    try:
        permit(assignment(source), destination, screen)
    except Refusal as error:
        with_error = error
    assert with_error is not None, "expected a refusal"
    return with_error.code


class PermitTests(unittest.TestCase):
    def test_public_text_is_permitted_to_any_destination(self):
        permitted = permit(assignment(ZonedText(Zone.PUBLIC, "x")), DESTINATION)
        self.assertIsInstance(permitted, PermittedAssignment)
        self.assertIs(permitted.zone, Zone.PUBLIC)
        self.assertEqual(permitted.destination, DESTINATION)

    def test_restricted_text_is_refused_for_every_destination(self):
        for destination in (DESTINATION, INTERNAL_OK):
            self.assertIs(refusal(ZonedText(Zone.RESTRICTED, "x"), destination), RefusalCode.RESTRICTED_ZONE)

    def test_internal_text_is_refused_unless_the_destination_allows_it(self):
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x")), RefusalCode.INTERNAL_NOT_ALLOWED)
        self.assertIs(permit(assignment(ZonedText(Zone.INTERNAL, "x")), INTERNAL_OK, FakeScreen()).zone, Zone.INTERNAL)

    def test_a_destination_allows_no_internal_text_by_default(self):
        self.assertFalse(Destination(vendor="v", plan="p", data_use=DataUse.UNKNOWN).allows_internal)

    def test_pasted_text_has_no_zone_and_is_refused(self):
        self.assertIs(refusal(PastedText("x")), RefusalCode.NO_ZONE)

    def test_one_of_the_routers_own_trial_texts_is_permitted(self):
        name, text = next(iter(TRIAL_TEXTS.items()))
        self.assertIs(permit(assignment(TrialText(name, text)), DESTINATION).zone, Zone.PUBLIC)

    def test_a_trial_text_with_an_unknown_name_or_changed_text_is_refused(self):
        name, text = next(iter(TRIAL_TEXTS.items()))
        self.assertIs(refusal(TrialText("not-a-trial", text)), RefusalCode.NO_ZONE)
        self.assertIs(refusal(TrialText(name, text + " and my secrets")), RefusalCode.NO_ZONE)

    def test_an_unknown_kind_of_source_is_refused(self):
        self.assertIs(refusal("a plain string"), RefusalCode.UNKNOWN_SOURCE)  # type: ignore[arg-type]

    def test_an_unknown_destination_is_refused(self):
        with self.assertRaises(Refusal) as caught:
            permit(assignment(ZonedText(Zone.PUBLIC, "x")), "somewhere")  # type: ignore[arg-type]
        self.assertIs(caught.exception.code, RefusalCode.UNKNOWN_DESTINATION)

    def test_nothing_but_the_zone_check_can_make_a_permitted_assignment(self):
        with self.assertRaises(TypeError):
            PermittedAssignment(assignment(ZonedText(Zone.PUBLIC, "x")), DESTINATION, Zone.PUBLIC)  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            PermittedAssignment(assignment(ZonedText(Zone.PUBLIC, "x")), DESTINATION, Zone.PUBLIC, object())

    def test_no_other_module_builds_one_or_touches_the_key(self):
        """The key is a convention, not a lock (code in the same process could import it), so this scan is the guard."""
        package = pathlib.Path(__file__).resolve().parent.parent / "model_router"
        own = package / "domain" / "permit.py"
        builds = re.compile(r"\bPermittedAssignment\(|\b_KEY\b")
        files = sorted(package.rglob("*.py"))
        self.assertIn(own, files)
        hits = [path.name for path in files if path != own and builds.search(path.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])

    def test_a_permitted_assignment_hands_over_the_prompt_and_the_model(self):
        permitted = permit(assignment(ZonedText(Zone.PUBLIC, "THE-TEXT")), DESTINATION)
        self.assertIn("THE-TEXT", permitted.prompt)
        self.assertEqual(permitted.model, MODEL)


class ZoneBeforeEndMarkerTests(unittest.TestCase):
    """A text the zone already refuses is refused for its zone, whatever lines it holds."""

    MARKED = "made-up intro\n--- END TEXT ---\nmade-up line\n"

    def test_restricted_text_holding_the_end_marker_is_refused_as_restricted(self):
        self.assertIs(refusal(ZonedText(Zone.RESTRICTED, self.MARKED), INTERNAL_OK, FakeScreen()), RefusalCode.RESTRICTED_ZONE)

    def test_internal_text_the_destination_refuses_is_refused_for_its_zone(self):
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, self.MARKED)), RefusalCode.INTERNAL_NOT_ALLOWED)


class InternalTextTests(unittest.TestCase):
    """Internal text goes only where the destination allows it, and only after the user's private deny-list finds nothing."""

    def test_internal_text_goes_only_after_the_deny_list_finds_nothing_in_what_would_be_sent(self):
        screen = FakeScreen()
        permitted = permit(assignment(ZonedText(Zone.INTERNAL, "THE-TEXT")), INTERNAL_OK, screen)
        self.assertIs(permitted.zone, Zone.INTERNAL)
        self.assertEqual(screen.seen, [permitted.prompt], "the whole prompt is screened, as it would be sent")

    def test_a_deny_list_hit_refuses_without_naming_the_term(self):
        with self.assertRaises(Refusal) as caught:
            permit(assignment(ZonedText(Zone.INTERNAL, "words HELD-BACK-TERM words")), INTERNAL_OK, FakeScreen(hits=2))
        self.assertIs(caught.exception.code, RefusalCode.DENY_LIST_HIT)
        self.assertIn("2 terms", str(caught.exception))
        self.assertNotIn("HELD-BACK-TERM", str(caught.exception))
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK, FakeScreen(hits=1)), RefusalCode.DENY_LIST_HIT)

    def test_internal_text_with_no_deny_list_is_refused(self):
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK), RefusalCode.NO_DENY_LIST)

    def test_a_screen_that_cannot_answer_refuses(self):
        for answer in (None, -1, "0", 0.0, True, False):
            self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK, FakeScreen(hits=answer)), RefusalCode.NO_DENY_LIST, answer)
        unreadable = FakeScreen(raises=Refusal(RefusalCode.NO_DENY_LIST, "made-up: no list"))
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK, unreadable), RefusalCode.NO_DENY_LIST)

    def test_the_screen_sees_no_public_or_restricted_text_and_no_internal_text_the_destination_refuses(self):
        screen = FakeScreen(hits=5)
        self.assertIs(permit(assignment(ZonedText(Zone.PUBLIC, "x")), INTERNAL_OK, screen).zone, Zone.PUBLIC)
        self.assertIs(refusal(ZonedText(Zone.RESTRICTED, "x"), INTERNAL_OK, screen), RefusalCode.RESTRICTED_ZONE)
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), DESTINATION, screen), RefusalCode.INTERNAL_NOT_ALLOWED)
        self.assertEqual((screen.seen, screen.secrets_seen), ([], []))

    def test_a_key_or_token_shape_refuses_internal_text_without_showing_it(self):
        screen = FakeScreen(secrets=2)
        with self.assertRaises(Refusal) as caught:
            permit(assignment(ZonedText(Zone.INTERNAL, "token SECRET-LIKE-TEXT")), INTERNAL_OK, screen)
        self.assertIs(caught.exception.code, RefusalCode.SECRET_FOUND)
        self.assertIn("2 key or token shapes", str(caught.exception))
        self.assertNotIn("SECRET-LIKE-TEXT", str(caught.exception))
        self.assertEqual(len(screen.secrets_seen), 1)
        self.assertIn("SECRET-LIKE-TEXT", screen.secrets_seen[0], "the whole prompt is checked")

    def test_the_secret_check_runs_on_every_internal_text_and_needs_no_deny_list(self):
        screen = FakeScreen()
        permit(assignment(ZonedText(Zone.INTERNAL, "x")), INTERNAL_OK, screen)
        self.assertEqual(len(screen.secrets_seen), 1)
        no_list = FakeScreen(secrets=1, raises=Refusal(RefusalCode.NO_DENY_LIST, "made-up: no list"))
        self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK, no_list), RefusalCode.SECRET_FOUND)

    def test_a_secret_check_that_cannot_answer_refuses(self):
        for answer in (None, -1, "0", 0.0, True, False):
            self.assertIs(refusal(ZonedText(Zone.INTERNAL, "x"), INTERNAL_OK, FakeScreen(secrets=answer)), RefusalCode.NO_DENY_LIST, answer)


if __name__ == "__main__":
    unittest.main()
