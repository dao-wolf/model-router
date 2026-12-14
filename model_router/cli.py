"""The command line, and the one place that wires adapters to the use cases (the composition root)."""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import unicodedata
from pathlib import Path
from typing import Mapping, TextIO

from model_router.adapters.agy_cli import HYDROGEN, NEON, RUNNER_ID, AgyCli, parse_variant, variant_name
from model_router.adapters.deny_list import DenyListFile, default_denylist
from model_router.adapters.git_changes import GitChangeSource
from model_router.adapters.instruction_files import load_check_type
from model_router.adapters.settings import config_dir, load_allowed_models, load_internal_text, state_dir
from model_router.adapters.state_files import JsonReadinessStore, KeyedHasher, SystemClock
from model_router.adapters.terminal_go import TerminalGo
from model_router.adapters.usage_jsonl import JsonlUsageLog
from model_router.adapters.zone_files import load_zone_config
from model_router.app.doctor import BatchReport, check_readiness, check_readiness_batch
from model_router.app.run_task import FileRef, RepoRef, RunResult, RunTask
from model_router.domain.models import AllowedModels, Effort, ModelId
from model_router.domain.outcome import Outcome
from model_router.domain.routing import CHECK_TYPES, CODE_REVIEW, TEXT_BEGIN, TEXT_END, Primary
from model_router.domain.usage import MAX_PURPOSE_CHARS, Purpose
from model_router.domain.zones import Refusal, RefusalCode

_MR = "python3 -I -B scripts/mr.py"
FIX_COMMAND = f"{_MR} doctor"
DEFAULT_MODEL, DEFAULT_EFFORT = HYDROGEN, Effort.MEDIUM
CHECK_MODEL, CHECK_EFFORT = NEON, Effort.XHIGH  # the check types' default (ADR revision 11); --model and --effort override it
EXIT_OK, EXIT_NOT_SENT, EXIT_FAILED = 0, 2, 3


def _printable(text: str) -> str:
    """Drop control characters (terminal escape sequences) and format characters (for example bidirectional overrides
    and zero-width characters) from a model's reply before it reaches the terminal. Line breaks and tabs stay."""
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mr", description="Send one text to an outside model, with the zone check and a typed go. Public text may go; "
                               "internal text only where your internal-text.json allows it and your deny-list finds nothing.")
    offered = ", ".join(sorted(model.value for model in AgyCli.capabilities.models))
    parser.add_argument("--model", help=f"the model to use: {offered} (default: {DEFAULT_MODEL.value}; "
                                        f"{CHECK_MODEL.value} for check)")
    parser.add_argument("--effort", choices=[level.value for level in Effort],
                        help=f"how hard the model thinks; not every model has every level (default: {DEFAULT_EFFORT.value}; "
                             f"{CHECK_EFFORT.value} for check)")
    commands = parser.add_subparsers(dest="command", required=True)
    purpose = (f"what this run is for, in at most {MAX_PURPOSE_CHARS} characters; kept only in your local usage log, "
               "after the same key, token and deny-list checks as internal text, and never sent")
    review = commands.add_parser(
        "review", help="send one file, or a repository's change where it is, for code review",
        description="Reviews one file under your zone map's root, or with --repo the change in a git repository that "
                    "`repos` in your zone map lists, read where it is: nothing is copied. The repository's zone comes "
                    "from that list, never from the command, and the changed files can only make it stricter or refuse "
                    "the change. Untracked files and unstaged changes are never included.",
    )
    review.add_argument("file", nargs="?", help="a file under your zone map's root")
    review.add_argument("--repo", metavar="PATH", help="a folder in a listed git repository: review the commits on its "
                        "branch since it left main (from their merge-base with the branch main)")
    review.add_argument("--staged", action="store_true", help="with --repo, review what is staged instead")
    review.add_argument("--purpose", default="", help=purpose)
    check = commands.add_parser(
        "check", help="send one file for one check type, by default to " f"{CHECK_MODEL.value} at {CHECK_EFFORT.value}",
        description="Runs one check type on one file. Print the same instruction for a run on another model with "
                    "`instruction <type>`. A quota or login message stops the run: no other model or effort is tried.",
    )
    check.add_argument("type", choices=CHECK_TYPES)
    check.add_argument("file")
    check.add_argument("--purpose", required=True, help=purpose)
    instruction = commands.add_parser("instruction", help="print a check type's instruction, exactly as the router sends it")
    instruction.add_argument("type", choices=CHECK_TYPES)
    doctor = commands.add_parser(
        "doctor", help="check that a model works with its tools off: two live calls per model and effort",
        description="With no names, checks --model at --effort, asking for a go before each call. With names from "
                    "`agy models` (for example gemini-4-neon-high), shows every call first and asks for one go.",
    )
    doctor.add_argument("ids", nargs="*", help="models and effort levels to check on one go, as `agy models` names them")
    return parser


def _fix_command(model: ModelId, effort: Effort) -> str:
    """The readiness check to run for this model and effort."""
    if (model, effort) == (DEFAULT_MODEL, DEFAULT_EFFORT):
        return FIX_COMMAND
    return f"{FIX_COMMAND} {variant_name(model, effort)}"


def _call(result: RunResult | None, *, denied: bool = False) -> str:
    if result is None:
        return "-"
    tokens = "tokens unknown" if result.tokens is None else f"{result.tokens:,} tokens"
    text = f"{result.outcome.value}, {tokens}"
    return f"{text}, {result.denied_tool_attempts} denied" if denied else text


def _batch_table(report: BatchReport) -> str:
    """One line per model and effort: what each call did, and whether it was admitted. Then why any was not."""
    lines = ["", f"{'model and effort':<26} {'harmless call':<24} {'switch test':<34} result"]
    notes = []
    for row in report.rows:
        name = variant_name(row.policy.model, row.policy.effort)
        if row.report is None:
            lines.append(f"{name:<26} {'-':<24} {'-':<34} not run: the batch stopped first")
            continue
        first, second = (list(row.report.calls) + [None, None])[:2]
        result = "admitted" if row.report.ready else f"not admitted ({row.report.reason_code})"
        lines.append(f"{name:<26} {_call(first):<24} {_call(second, denied=True):<34} {result}")
        if not row.report.ready:
            notes.append(f"{name}: {row.report.message}")
    return "\n".join([*lines, *notes, report.message])


def _print_instruction(name: str, stdout: TextIO, stderr: TextIO) -> int:
    """The check type's instruction on stdout, exactly as the router sends it; how it frames the text on stderr."""
    try:
        instruction = load_check_type(name).instruction
    except ValueError as error:
        print(f"refused: {error}", file=stderr)
        return EXIT_NOT_SENT
    stdout.write(instruction + "\n")
    print(f"The router sends this instruction, a blank line, then the text between a line {TEXT_BEGIN} and a line "
          f"{TEXT_END}. Give another model the same.", file=stderr)
    return EXIT_OK


def main(argv: list[str], environ: Mapping[str, str] | None = None, stdin: TextIO | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    environ = os.environ if environ is None else environ
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    args = _parser().parse_args(argv)
    if args.command == "instruction":
        return _print_instruction(args.type, stdout, stderr)
    checking = args.command == "check"
    try:
        if args.command == "review" and (args.file is None) == (args.repo is None):
            raise ValueError("review takes a file or --repo, not both and not neither")
        if args.command == "review" and args.staged and args.repo is None:
            raise ValueError("--staged goes with --repo")
        model_id = ModelId(args.model or (CHECK_MODEL if checking else DEFAULT_MODEL).value)
        effort = Effort(args.effort or (CHECK_EFFORT if checking else DEFAULT_EFFORT).value)
        use_case = load_check_type(args.type) if checking else CODE_REVIEW
        purpose = Purpose.given(getattr(args, "purpose", ""))
        if checking and not purpose.text:
            raise ValueError("a check needs a purpose: say what it is for with --purpose")
        batch = [Primary(model, effort=level) for model, level in map(parse_variant, getattr(args, "ids", []))]
        config, state = config_dir(environ), state_dir(environ)
        allowed = load_allowed_models(config / "allowed-models.json", AllowedModels(frozenset(AgyCli.capabilities.models)))
        zone_source = load_zone_config(Path(environ.get("MR_ZONE_MAP") or config / "zone-map.json"))
        internal = load_internal_text(config / "internal-text.json")
        if internal.runners - {RUNNER_ID}:
            raise Refusal(RefusalCode.CONFIG_INVALID, f"internal-text.json names a runner the router does not have; it has {RUNNER_ID}")
        scratch = Path(environ.get("MR_AGY_SCRATCH") or state / "agy-scratch")
        model = AgyCli(binary=environ.get("MR_AGY") or None, scratch=scratch, environ=environ,
                       allows_internal=RUNNER_ID in internal.runners)
        store = JsonReadinessStore(state / "readiness.json")
        clock = SystemClock()
        fix = f"{FIX_COMMAND} {' '.join(args.ids)}" if batch else _fix_command(model_id, effort)
        run_task = RunTask(
            zone_source=zone_source, model=model, allowed=allowed, log=JsonlUsageLog(state / "usage.jsonl"), clock=clock,
            hasher=KeyedHasher(config / "log-key"), approver=TerminalGo(stdin, stderr), readiness=store,
            new_id=lambda: secrets.token_hex(6), fix_command=fix,
            screen=DenyListFile(internal.denylist or default_denylist(environ)),
            changes=GitChangeSource(zone_source.zone_map, zone_source.root, environ=environ),
        )
        policy = Primary(model_id, effort=effort)
    except (Refusal, ValueError) as error:
        print(f"refused before any call: {error}", file=stderr)
        return EXIT_NOT_SENT
    if args.command == "doctor" and batch:
        batch_report = check_readiness_batch(
            run_task=run_task, model=model, store=store, clock=clock, policies=batch,
            fix_command=fix, approver=TerminalGo(stdin, stderr),
        )
        print(_batch_table(batch_report) if batch_report.rows else batch_report.message, file=stderr)
        return EXIT_OK if batch_report.ready else EXIT_NOT_SENT
    if args.command == "doctor":
        report = check_readiness(run_task=run_task, model=model, store=store, clock=clock, policy=policy, fix_command=fix)
        print(report.message, file=stderr)
        return EXIT_OK if report.ready else EXIT_NOT_SENT
    repo = getattr(args, "repo", None)
    source = RepoRef(repo, staged=args.staged) if repo is not None else FileRef(args.file)
    result = run_task.execute(source, use_case, policy, purpose=purpose)
    print(f"{result.message} (run {result.run_id})", file=stderr)
    if not result.log_ok:
        print("warning: the usage log could not be written for this run", file=stderr)
    if result.outcome is Outcome.DONE and result.reply_text is not None:
        stdout.write(_printable(result.reply_text))
        return EXIT_OK
    return EXIT_NOT_SENT if result.outcome in (Outcome.REFUSED, Outcome.NOT_READY, Outcome.CANCELLED) else EXIT_FAILED
