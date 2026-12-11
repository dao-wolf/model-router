"""Adapter for the Approver port: the user types `go` on the terminal, once per call (ADR decision 8)."""
from __future__ import annotations

from typing import TextIO

from model_router.app.ports import GoRequest
from model_router.domain.zones import Refusal, RefusalCode


class TerminalGo:
    def __init__(self, stdin: TextIO, prompt_out: TextIO) -> None:
        self._in = stdin
        self._out = prompt_out

    def ask(self, request: GoRequest) -> bool:
        if not (self._in.isatty() and self._out.isatty()):
            raise Refusal(RefusalCode.NOT_ATTENDED, "a go is typed on a terminal, and there is none")
        lines = [
            "",
            "About to send text to an outside model:",
            f"  destination : {request.vendor} / {request.plan} (plan data use: {request.data_use})",
            f"  runner      : {request.runner_id}",
            f"  model       : {request.model}",
            f"  zone        : {request.zone}",
            f"  size        : {request.text_chars} characters",
            f"  policy      : {request.policy}",
            f"  use case    : {request.use_case}",
            "Type go and press Return to send it. Anything else cancels.",
            "> ",
        ]
        self._out.write("\n".join(lines))
        self._out.flush()
        return self._in.readline().strip() == "go"
