"""The command line, and the one place that wires adapters to the use cases (the composition root)."""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import unicodedata
from pathlib import Path
from typing import Mapping, TextIO

from model_router.adapters.agy_cli import HYDROGEN, AgyCli
from model_router.adapters.settings import config_dir, load_allowed_models, state_dir
from model_router.adapters.state_files import JsonReadinessStore, KeyedHasher, SystemClock
from model_router.adapters.terminal_go import TerminalGo
from model_router.adapters.usage_jsonl import JsonlUsageLog
from model_router.adapters.zone_files import load_zone_config
from model_router.app.doctor import check_readiness
from model_router.app.run_task import FileRef, RunTask
from model_router.domain.models import AllowedModels, ModelId
from model_router.domain.outcome import Outcome
from model_router.domain.routing import CODE_REVIEW, Primary
from model_router.domain.zones import Refusal

FIX_COMMAND = "python3 -I -B scripts/mr.py doctor"
DEFAULT_MODEL = HYDROGEN
EXIT_OK, EXIT_NOT_SENT, EXIT_FAILED = 0, 2, 3


def _printable(text: str) -> str:
    """Drop control characters (terminal escape sequences) from a model's reply before it reaches the terminal."""
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mr", description="Send one public text to an outside model, with the zone check and a typed go.")
    parser.add_argument("--model", default=DEFAULT_MODEL.value, help="the model to use (must be on the allowed list)")
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review", help="send one file for code review")
    review.add_argument("file")
    commands.add_parser("doctor", help="check that the runner works with its tools off (two live calls, each on your go)")
    return parser


def main(argv: list[str], environ: Mapping[str, str] | None = None, stdin: TextIO | None = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    environ = os.environ if environ is None else environ
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    args = _parser().parse_args(argv)
    try:
        model_id = ModelId(args.model)
        config, state = config_dir(environ), state_dir(environ)
        allowed = load_allowed_models(config / "allowed-models.json", AllowedModels(frozenset({DEFAULT_MODEL})))
        zone_source = load_zone_config(Path(environ.get("MR_ZONE_MAP") or config / "zone-map.json"))
        scratch = Path(environ.get("MR_AGY_SCRATCH") or state / "agy-scratch")
        model = AgyCli(binary=environ.get("MR_AGY") or None, scratch=scratch, environ=environ)
        store = JsonReadinessStore(state / "readiness.json")
        clock = SystemClock()
        run_task = RunTask(
            zone_source=zone_source, model=model, allowed=allowed, log=JsonlUsageLog(state / "usage.jsonl"), clock=clock,
            hasher=KeyedHasher(config / "log-key"), approver=TerminalGo(stdin, stderr), readiness=store,
            new_id=lambda: secrets.token_hex(6), fix_command=FIX_COMMAND,
        )
        policy = Primary(model_id)
    except (Refusal, ValueError) as error:
        print(f"refused before any call: {error}", file=stderr)
        return EXIT_NOT_SENT
    if args.command == "doctor":
        report = check_readiness(run_task=run_task, model=model, store=store, clock=clock, policy=policy, fix_command=FIX_COMMAND)
        print(report.message, file=stderr)
        return EXIT_OK if report.ready else EXIT_NOT_SENT
    result = run_task.execute(FileRef(args.file), CODE_REVIEW, policy)
    print(f"{result.message} (run {result.run_id})", file=stderr)
    if not result.log_ok:
        print("warning: the usage log could not be written for this run", file=stderr)
    if result.outcome is Outcome.DONE and result.reply_text is not None:
        stdout.write(_printable(result.reply_text))
        return EXIT_OK
    return EXIT_NOT_SENT if result.outcome in (Outcome.REFUSED, Outcome.NOT_READY, Outcome.CANCELLED) else EXIT_FAILED
