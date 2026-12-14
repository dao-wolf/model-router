"""Made-up collaborators. FakeModel is the plug-and-play proof: a second adapter that needs no core change."""
from model_router.domain.models import (
    DataUse,
    Destination,
    Effort,
    ModelFailure,
    ModelId,
    ModelReply,
    RunnerCapabilities,
    ToolsOffGuarantee,
    Usage,
)
from model_router.domain.readiness import ReadinessRecord, ReadinessWriteError, RunnerReadiness
from model_router.domain.usage import LogWriteError
from model_router.domain.zones import Zone, ZonedText

FAKE_MODEL = ModelId("fake-model-small")
FAKE_OTHER = ModelId("fake-model-large")
FAKE_VERSION = "9.9.9"


class FakeModel:
    """A pretend runner with its own made-up name. It knows nothing the core does not offer to every adapter."""

    destination = Destination(vendor="fake-vendor", plan="fake-plan", data_use=DataUse.DOES_NOT_TRAIN)
    capabilities = RunnerCapabilities(
        runner_id="fake-runner",
        models={FAKE_MODEL: frozenset({Effort.LOW, Effort.MEDIUM}), FAKE_OTHER: frozenset({Effort.MEDIUM, Effort.HIGH})},
        tools_off=ToolsOffGuarantee.REMOVED,
        tested_versions=frozenset({FAKE_VERSION}),
        max_input_chars=10_000,
    )

    def __init__(self, reply_text="1. line 3: a made-up defect", failure=None, version=FAKE_VERSION, raises=None, zone=None, denied=0):
        self.reply_text = reply_text
        self.failure = failure
        self.version = version
        self.raises = raises
        self.zone = zone
        self.denied = denied
        self.calls = []
        self.prepared = 0

    def installed_version(self):
        return self.version

    def prepare(self):
        self.prepared += 1

    def run(self, permitted):
        self.calls.append(permitted)
        if self.raises is not None:
            raise self.raises
        if self.failure is not None:
            raise ModelFailure(self.failure, "fake-reason")
        return ModelReply(
            text=self.reply_text,
            zone=self.zone or permitted.zone,
            model=permitted.model,
            usage=Usage(10, 5, 15),
            tools_off_proof="fake-proof",
            denied_tool_attempts=self.denied,
        )


class MemoryLog:
    def __init__(self, fail_on=()):
        self.records = []
        self.fail_on = set(fail_on)

    def append(self, record):
        if record.phase in self.fail_on:
            raise LogWriteError("disk full")
        self.records.append(record)

    def lines(self):
        return [record.to_json_line() for record in self.records]


class FakeClock:
    def now(self):
        return "2026-12-10T20:00:00Z"


class FakeHasher:
    def keyed_hash(self, text):
        return "h" + str(len(text))


class FakeApprover:
    def __init__(self, answer=True, raises=None):
        self.answer = answer
        self.raises = raises
        self.requests = []
        self.batches = []

    def ask_many(self, requests):
        self.batches.append(list(requests))
        if self.raises is not None:
            raise self.raises
        return self.answer

    def ask(self, request):
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        return self.answer


class MemoryReadiness:
    def __init__(self, record=None):
        self.record = None  # the last result saved, for tests to look at
        self._states = {}
        if record is not None:
            self._keep(record)

    def _keep(self, record):
        self.record = record
        self._states[record.runner_id] = self._states.get(record.runner_id, RunnerReadiness()).with_result(record)

    def last(self, runner_id, model, effort):
        return self._states.get(runner_id, RunnerReadiness()).last(model, effort)

    def save(self, record):
        self._keep(record)


class UnwritableReadiness(MemoryReadiness):
    """A store that reads its record but cannot save, as with a full disk."""

    def save(self, record):
        raise ReadinessWriteError("made-up write failure")


def ready_record(version=FAKE_VERSION, runner_id="fake-runner", model=FAKE_MODEL.value, effort="medium"):
    return ReadinessRecord(runner_id=runner_id, version=version, status="ready", checked_at="2026-12-10T19:00:00Z", model=model,
                           effort=effort)


class FakeScreen:
    """A deny-list screen that gives a set answer, and remembers each text it was shown."""

    def __init__(self, hits=0, raises=None, secrets=0):
        self.answer = hits
        self.secret_answer = secrets
        self.raises = raises  # for the deny-list only: the secret check needs no list
        self.seen = []
        self.secrets_seen = []

    def hits(self, text):
        self.seen.append(text)
        if self.raises is not None:
            raise self.raises
        return self.answer

    def secrets(self, text):
        self.secrets_seen.append(text)
        return self.secret_answer


class StaticZoneSource:
    def __init__(self, zone=Zone.PUBLIC, text="a made-up diff"):
        self.zone = zone
        self.text = text
        self.paths = []

    def read_zoned(self, path):
        self.paths.append(path)
        return ZonedText(zone=self.zone, text=self.text)


class StaticChangeSource:
    """A pretend change source: one made-up change, or a refusal."""

    def __init__(self, zone=Zone.PUBLIC, text="a made-up branch change", raises=None):
        self.zone = zone
        self.text = text
        self.raises = raises
        self.calls = []

    def read_change(self, repo, staged):
        self.calls.append((repo, staged))
        if self.raises is not None:
            raise self.raises
        return ZonedText(zone=self.zone, text=self.text)
