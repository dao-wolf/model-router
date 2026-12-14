"""Adapter for the Approver port: the user types `go` on the terminal, once per call (ADR decision 8)."""
from __future__ import annotations

from typing import Sequence, TextIO

from model_router.app.ports import GoRequest
from model_router.domain.zones import Refusal, RefusalCode


class TerminalGo:
    def __init__(self, stdin: TextIO, prompt_out: TextIO) -> None:
        self._in = stdin
        self._out = prompt_out

    def _need_a_terminal(self) -> None:
        if not (self._in.isatty() and self._out.isatty()):
            raise Refusal(RefusalCode.NOT_ATTENDED, "a go is typed on a terminal, and there is none")

    def _answer(self, lines: list[str]) -> bool:
        self._out.write("\n".join(lines))
        self._out.flush()
        return self._in.readline().strip() == "go"

    def ask_many(self, requests: Sequence[GoRequest]) -> bool:
        self._need_a_terminal()
        requests = list(requests)
        if not requests:
            return False
        if len({(r.vendor, r.plan, r.data_use, r.runner_id, r.policy) for r in requests}) != 1:
            raise Refusal(RefusalCode.BAD_POLICY, "one go covers calls to one destination only")
        first = requests[0]
        lines = [
            "",
            f"About to send {len(requests)} calls to an outside model, on one go:",
            f"  destination : {first.vendor} / {first.plan} (plan data use: {first.data_use})",
            f"  runner      : {first.runner_id}",
            f"  policy      : {first.policy}",
            "",
            f"  {'#':>3}  {'model':<26} {'effort':<7} {'zone':<7} {'chars':>6}  {'text':<24} use case",
        ]
        for number, r in enumerate(requests, start=1):
            lines.append(f"  {number:>3}  {r.model:<26} {r.effort:<7} {r.zone:<7} {r.text_chars:>6}  {r.source:<24} {r.use_case}")
        lines += [
            "",
            "Only the calls listed are sent, each at most once. A quota or login message stops the rest.",
            "Type go and press Return to send them. Anything else cancels all of them.",
            "> ",
        ]
        return self._answer(lines)

    def ask(self, request: GoRequest) -> bool:
        self._need_a_terminal()
        lines = [
            "",
            "About to send text to an outside model:",
            f"  destination : {request.vendor} / {request.plan} (plan data use: {request.data_use})",
            f"  runner      : {request.runner_id}",
            f"  model       : {request.model}",
            f"  effort      : {request.effort}",
            f"  zone        : {request.zone}",
            f"  size        : {request.text_chars} characters",
            f"  policy      : {request.policy}",
            f"  use case    : {request.use_case}",
            f"  text        : {request.source}",
            *([f"  purpose     : {request.purpose}"] if request.purpose else []),
            "Type go and press Return to send it. Anything else cancels.",
            "> ",
        ]
        return self._answer(lines)
