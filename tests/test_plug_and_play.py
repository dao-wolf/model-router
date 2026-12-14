"""Plug-and-play proof: the core names no vendor, harness or model, and a second, made-up
adapter plugs into ModelPort with no change to the core."""
import ast
import pathlib
import re
import unittest

from model_router.adapters.agy_cli import AgyCli
from model_router.app.doctor import check_readiness
from model_router.app.run_task import FileRef, RunTask
from model_router.domain.models import (
    AllowedModels, DataUse, Destination, Effort, ModelFailure, ModelId, ModelPort, ModelReply, RunnerCapabilities, ToolsOffGuarantee, Usage,
)
from model_router.domain.outcome import Outcome
from model_router.domain.routing import CODE_REVIEW, Primary
from model_router.domain.zones import Zone
from tests.fakes import (
    FAKE_MODEL, FakeApprover, FakeClock, FakeHasher, FakeModel, FakeScreen, MemoryLog, MemoryReadiness, StaticZoneSource,
    ready_record,
)

PACKAGE = pathlib.Path(__file__).resolve().parent.parent / "model_router"
CORE = [PACKAGE / "domain", PACKAGE / "app"]
# Vendors, harnesses and model families. They may appear in adapters and in the composition root, never in the core.
NAMES = re.compile(
    r"\b(agy|antigravity|gemini|google|hydrogen|codex|openai|chatgpt|gpt|claude|anthropic|opus|sonnet|haiku|fable|"
    r"llama|ollama|mistral|lmstudio|vllm|copilot)\b", re.I)


def core_files():
    return sorted(path for folder in CORE for path in folder.rglob("*.py"))


class CoreNamesNoVendorTests(unittest.TestCase):
    def test_there_are_core_files_to_check(self):
        self.assertGreater(len(core_files()), 8)

    def test_no_core_file_names_a_vendor_harness_or_model(self):
        hits = [(path.name, match.group(0)) for path in core_files() for match in NAMES.finditer(path.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])

    def test_no_core_file_imports_an_adapter_or_anything_outside_the_standard_library_and_core(self):
        stdlib = set(__import__("sys").stdlib_module_names)
        bad = []
        for path in core_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for module in modules:
                    root = module.split(".")[0]
                    if module.startswith("model_router.adapters") or (root != "model_router" and root not in stdlib and root != "__future__"):
                        bad.append((path.name, module))
        self.assertEqual(bad, [])

    def test_the_core_does_not_start_programs_or_open_connections(self):
        for path in core_files():
            text = path.read_text(encoding="utf-8")
            for forbidden in ("subprocess", "socket", "urllib", "http.client", "os.environ"):
                self.assertNotIn(forbidden, text, f"{path.name} uses {forbidden}")


def prompt_is_trial(prompt):
    from model_router.domain.trial_texts import READY
    return prompt == READY


class LoopbackStyleModel:
    """A made-up second adapter shaped like the next slice's local model: an endpoint on this machine, no CLI, no tools to
    switch off, internal text welcome. It shares no code with the Gemini adapter and needs no core change."""

    destination = Destination(vendor="made-up-local", plan="this-machine", data_use=DataUse.DOES_NOT_TRAIN, allows_internal=True)
    capabilities = RunnerCapabilities(
        runner_id="made-up-endpoint", models={ModelId("made-up-small"): frozenset({Effort.MEDIUM})},
        tools_off=ToolsOffGuarantee.REMOVED, tested_versions=frozenset({"api-1"}), max_input_chars=50_000,
    )

    def __init__(self):
        self.seen = []

    def installed_version(self):
        return "api-1"

    def prepare(self):
        pass

    def run(self, permitted):
        self.seen.append(permitted.prompt)
        if "fail" in permitted.prompt:
            raise ModelFailure(Outcome.TIMED_OUT, "endpoint-slow")
        return ModelReply(text="ready" if prompt_is_trial(permitted.prompt) else "made-up answer", zone=permitted.zone, model=permitted.model, usage=Usage(None, None, None),
                          tools_off_proof="no-tools-offered")


def build_for(model, zone, allowed, text="a made-up text", screen="clean"):
    store = MemoryReadiness(None)
    task = RunTask(
        zone_source=StaticZoneSource(zone=zone, text=text), model=model, allowed=AllowedModels(frozenset({allowed})), log=MemoryLog(),
        clock=FakeClock(), hasher=FakeHasher(), approver=FakeApprover(),
        readiness=store, new_id=iter(f"r{i}" for i in range(1, 30)).__next__, fix_command="doctor",
        screen=FakeScreen() if screen == "clean" else screen,
    )
    return task, store


def local_ready_record():
    return ready_record(version="api-1", runner_id="made-up-endpoint", model="made-up-small")


class SecondAdapterTests(unittest.TestCase):
    def setUp(self):
        self.local = LoopbackStyleModel()
        (self.name,) = self.local.capabilities.models

    def test_both_adapters_and_the_fakes_satisfy_the_one_port(self):
        for model in (AgyCli(binary=None, scratch="/nonexistent-scratch-for-test/x", environ={}), FakeModel(), LoopbackStyleModel()):
            self.assertIsInstance(model, ModelPort)

    def test_a_made_up_local_style_adapter_runs_through_the_same_use_case_and_readiness_check(self):
        task, store = build_for(self.local, Zone.PUBLIC, self.name)
        report = check_readiness(run_task=task, model=self.local, store=store, clock=FakeClock(), policy=Primary(self.name), fix_command="doctor")
        self.assertTrue(report.ready, report.message)
        result = task.execute(FileRef("x.md"), CODE_REVIEW, Primary(self.name))
        self.assertIs(result.outcome, Outcome.DONE)
        self.assertEqual(result.reply_text, "made-up answer")

    def test_internal_text_goes_where_the_destination_allows_it(self):
        task, store = build_for(self.local, Zone.INTERNAL, self.name)
        store.save(local_ready_record())
        self.assertIs(task.execute(FileRef("x.md"), CODE_REVIEW, Primary(self.name)).outcome, Outcome.DONE)

    def test_internal_text_needs_the_deny_list_whatever_the_destination(self):
        task, store = build_for(self.local, Zone.INTERNAL, self.name, screen=None)
        store.save(local_ready_record())
        self.assertEqual(task.execute(FileRef("x.md"), CODE_REVIEW, Primary(self.name)).reason_code, "no-deny-list")

    def test_internal_text_is_refused_by_a_destination_that_does_not_allow_it(self):
        cloud = FakeModel()
        task, store = build_for(cloud, Zone.INTERNAL, FAKE_MODEL)
        store.save(ready_record())
        self.assertIs(task.execute(FileRef("x.md"), CODE_REVIEW, Primary(FAKE_MODEL)).outcome, Outcome.REFUSED)
        self.assertEqual(cloud.calls, [])

    def test_restricted_text_never_reaches_even_a_local_adapter(self):
        task, store = build_for(self.local, Zone.RESTRICTED, self.name)
        store.save(local_ready_record())
        self.assertIs(task.execute(FileRef("x.md"), CODE_REVIEW, Primary(self.name)).outcome, Outcome.REFUSED)
        self.assertEqual(self.local.seen, [])

    def test_a_failure_from_the_second_adapter_is_mapped_the_same_way(self):
        task, store = build_for(self.local, Zone.PUBLIC, self.name, text="please fail")
        store.save(local_ready_record())
        self.assertIs(task.execute(FileRef("x.md"), CODE_REVIEW, Primary(self.name)).outcome, Outcome.TIMED_OUT)


if __name__ == "__main__":
    unittest.main()
