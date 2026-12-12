"""Made-up collaborators. FakeModel is the plug-and-play proof: a second adapter that needs no core change."""
from model_router.domain.models import (
    DataUse,
    Destination,
    ModelFailure,
    ModelId,
    ModelReply,
    RunnerCapabilities,
    ToolsOffGuarantee,
    Usage,
)
from model_router.domain.readiness import ReadinessRecord, ReadinessWriteError
from model_router.domain.usage import LogWriteError
from model_router.domain.zones import Zone, ZonedText

FAKE_MODEL = ModelId("fake-model-small")
FAKE_VERSION = "9.9.9"


class FakeModel:
    """A pretend runner with its own made-up name. It knows nothing the core does not offer to every adapter."""

    destination = Destination(vendor="fake-vendor", plan="fake-plan", data_use=DataUse.DOES_NOT_TRAIN)
    capabilities = RunnerCapabilities(
        runner_id="fake-runner",
        models=frozenset({FAKE_MODEL}),
        effort_levels=frozenset({"low"}),
        tools_off=ToolsOffGuarantee.REMOVED,
        tested_versions=frozenset({FAKE_VERSION}),
        max_input_chars=10_000,
    )

    def __init__(self, reply_text="1. line 3: a made-up defect", failure=None, version=FAKE_VERSION, raises=None, zone=None):
        self.reply_text = reply_text
        self.failure = failure
        self.version = version
        self.raises = raises
        self.zone = zone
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

    def ask(self, request):
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        return self.answer


class MemoryReadiness:
    def __init__(self, record=None):
        self.record = record

    def last(self, runner_id):
        return self.record if self.record and self.record.runner_id == runner_id else None

    def save(self, record):
        self.record = record


class UnwritableReadiness(MemoryReadiness):
    """A store that reads its record but cannot save, as with a full disk."""

    def save(self, record):
        raise ReadinessWriteError("made-up write failure")


def ready_record(version=FAKE_VERSION, runner_id="fake-runner"):
    return ReadinessRecord(runner_id=runner_id, version=version, status="ready", checked_at="2026-12-10T19:00:00Z")


class StaticZoneSource:
    def __init__(self, zone=Zone.PUBLIC, text="a made-up diff"):
        self.zone = zone
        self.text = text
        self.paths = []

    def read_zoned(self, path):
        self.paths.append(path)
        return ZonedText(zone=self.zone, text=self.text)
