"""Adapter for ModelPort: Google's Antigravity CLI in headless mode (`agy -p`).

It runs the vendor's own unmodified tool, as the signed-in user, in a scratch folder. It never reads, stores or
passes on a login token (ADR decision 4). Tools: `agy` cannot remove its tools, only deny them, so the scratch
folder holds a deny-all hook, and the void rule in `agy_stream` discards any run that tried anything else.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import stat
import subprocess
from pathlib import Path
from typing import Mapping

from model_router.adapters.agy_stream import check_stream
from model_router.adapters.child_env import build_child_env
from model_router.adapters.private_files import REPO_ROOT, refuse_inside_repo
from model_router.domain.models import (
    DataUse,
    Destination,
    ModelFailure,
    ModelId,
    ModelReply,
    RunnerCapabilities,
    ToolsOffGuarantee,
)
from model_router.domain.outcome import Outcome
from model_router.domain.permit import PermittedAssignment
from model_router.domain.zones import RefusalCode

RUNNER_ID = "agy"
HYDROGEN = ModelId("gemini-4-hydrogen-medium")
EXTRA_ENV = ("TMPDIR", "LC_ALL", "USER", "LOGNAME")
TOOLS_OFF_PROOF = "deny-all-hook+allowed-events+void-rule"
_HOOK_LOG_LIMIT = 1_000_000

_DENY_SH = """#!/bin/sh
# Written by the model router. Denies every tool call and logs each attempt next to this file.
{ cat; echo; } >> "$(dirname "$0")/hook.log"
printf '{"decision":"deny","reason":"tools are off"}\\n'
"""


class AgyCli:
    destination = Destination(vendor="google", plan="personal-login", data_use=DataUse.UNKNOWN)
    capabilities = RunnerCapabilities(
        runner_id=RUNNER_ID,
        models=frozenset({HYDROGEN}),
        effort_levels=frozenset({"medium"}),
        tools_off=ToolsOffGuarantee.DENIED_AND_VOIDED,
        tested_versions=frozenset({"1.5.25", "1.5.28", "1.5.30"}),
        max_input_chars=100_000,
    )

    def __init__(
        self,
        *,
        binary: str | None,
        scratch: Path | str,
        environ: Mapping[str, str],
        print_timeout: str = "10m",
        process_timeout_seconds: float = 660,
    ) -> None:
        self._scratch = refuse_inside_repo(scratch, RefusalCode.LOG_UNWRITABLE, "scratch folder")
        self._env = build_child_env(environ, EXTRA_ENV)
        self._binary = binary if binary is not None else shutil.which("agy", path=self._env.get("PATH"))
        self._print_timeout = print_timeout
        self._process_timeout = process_timeout_seconds

    # --- ModelPort -----------------------------------------------------------------
    def installed_version(self) -> str | None:
        if not self._binary:
            return None
        try:
            done = subprocess.run(
                [self._binary, "--version"], env=self._env, stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=30, errors="replace",
            )
        except (OSError, subprocess.SubprocessError):
            return None
        match = re.search(r"\d+\.\d+\.\d+", done.stdout) if done.returncode == 0 else None
        return match.group(0) if match else None

    def prepare(self) -> None:
        """Make the scratch folder safe: private, a git repo, and the deny-all hook in place. Safe to repeat."""
        self._scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self._scratch, 0o700)
        agents = self._scratch / ".agents"
        agents.mkdir(mode=0o700, exist_ok=True)
        deny = agents / "deny.sh"
        if not deny.exists() or deny.read_text(encoding="utf-8") != _DENY_SH:
            deny.write_text(_DENY_SH, encoding="utf-8")
        os.chmod(deny, stat.S_IRWXU)
        hooks = agents / "hooks.json"
        wanted = (
            '{"router-deny-all": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", '
            f'"command": "{deny.resolve()}", "timeout": 10}}]}}]}}}}\n'
        )
        if not hooks.exists() or hooks.read_text(encoding="utf-8") != wanted:
            hooks.write_text(wanted, encoding="utf-8")
        log = agents / "hook.log"
        if log.exists() and log.stat().st_size > _HOOK_LOG_LIMIT:
            log.write_text("", encoding="utf-8")
        if not (self._scratch / ".git").exists():
            done = subprocess.run(["git", "init", "-q"], cwd=self._scratch, env=self._env, capture_output=True)
            if done.returncode != 0:
                raise RuntimeError("git init failed in the scratch folder")

    def run(self, permitted: PermittedAssignment) -> ModelReply:
        model = permitted.model
        if model not in self.capabilities.models:
            raise ValueError("this adapter does not offer that model")
        prompt = permitted.prompt
        if prompt.lstrip().startswith("-"):
            raise ValueError("a prompt must not begin like a flag")
        if not self._binary or not os.access(self._binary, os.X_OK):
            raise ModelFailure(Outcome.VOID, "runner-missing")
        self.prepare()
        hook_log = self._scratch / ".agents" / "hook.log"
        hook_log.touch(exist_ok=True)
        offset = hook_log.stat().st_size
        argv = [
            self._binary, "-p", prompt, "--model", model.value, "--mode", "accept-edits", "--sandbox",
            "--disable-slash-commands", "--print-timeout", self._print_timeout, "--output-format", "stream-json",
        ]
        process = subprocess.Popen(
            argv, cwd=self._scratch, env=self._env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=self._process_timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise ModelFailure(Outcome.TIMED_OUT, "process-timeout") from None
        with open(hook_log, "rb") as handle:
            handle.seek(offset)
            hook_delta = handle.read().decode("utf-8", errors="replace")
        verdict = check_stream(stdout, stderr, hook_delta, model.value)
        if verdict.outcome in (Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED):
            raise ModelFailure(verdict.outcome, verdict.reason_code)
        if process.returncode != 0:
            raise ModelFailure(Outcome.VOID, "exit-nonzero")
        if verdict.outcome is not None:
            raise ModelFailure(verdict.outcome, verdict.reason_code)
        return ModelReply(
            text=verdict.response, zone=permitted.zone, model=model, usage=verdict.usage,
            tools_off_proof=TOOLS_OFF_PROOF, denied_tool_attempts=verdict.denied_tool_attempts,
            duration_seconds=verdict.seconds,
        )


__all__ = ["AgyCli", "HYDROGEN", "RUNNER_ID", "REPO_ROOT"]
