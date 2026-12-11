"""The Antigravity CLI's stream-json output: the allowed-event list and the void rule (ADR decision 6).

The vendor's event names and flags live only in this adapter. A change in the tool changes this file.

Allowed: one `init` whose model is the pinned slug, `step_update` events whose step type is `user_input`,
`agent_response` or `checkpoint`, and one `result` with status SUCCESS. A tool attempt is allowed only if its
step ended in an error with no output AND the deny-all hook logged that attempt. Everything else voids the
run, including any event type not listed. A quota, limit or login message wins over a void: it stops the session.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from model_router.domain.models import Usage
from model_router.domain.outcome import Outcome

ALLOWED_EVENTS = frozenset({"init", "step_update", "result"})
PLAIN_STEPS = frozenset({"user_input", "agent_response", "checkpoint"})

_QUOTA = re.compile(r"quota|rate[ _-]?limit|resource[ _-]?exhausted|usage limit|too many requests|\b429\b|limit reached|exceeded", re.I)
_LOGIN = re.compile(r"sign(?:ed)?[ -]?in|log(?:ged)?[ -]?in|unauthenticated|unauthori[sz]ed|authenticat|\b401\b|credential|expired", re.I)


@dataclass(frozen=True)
class StreamVerdict:
    outcome: Outcome | None  # None means the run is valid
    reason_code: str
    response: str
    usage: Usage
    denied_tool_attempts: int
    seconds: float | None


def _void(reason: str, denied: int = 0) -> StreamVerdict:
    return StreamVerdict(Outcome.VOID, reason, "", Usage.unknown(), denied, None)


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _usage(raw: object) -> Usage:
    if not isinstance(raw, dict):
        return Usage.unknown()
    return Usage(_count(raw.get("input_tokens")), _count(raw.get("output_tokens")), _count(raw.get("total_tokens")))


def _hook_entries(hook_log: str) -> set[tuple[object, object]] | None:
    seen: set[tuple[object, object]] = set()
    for line in hook_log.splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            return None
        if isinstance(entry, dict) and entry.get("hookEventName") == "PreToolUse":
            call = entry.get("toolCall")
            seen.add((entry.get("stepIdx"), call.get("name") if isinstance(call, dict) else None))
    return seen


def _parse(stdout: str) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    bad: list[str] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad.append(line)
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad.append(line)
    return rows, bad


def _non_answer_text(stderr: str, rows: list[dict], bad: list[str]) -> str:
    """The text a quota or login message could be in: never the model's answer, never a tool step."""
    parts = [stderr, *bad]
    for row in rows:
        event = row.get("event")
        if event not in ALLOWED_EVENTS:
            parts.append(json.dumps(row))
        elif event == "result" and isinstance(row.get("result"), dict):
            parts.append(json.dumps({k: v for k, v in row["result"].items() if k not in ("response", "usage")}))
    return "\n".join(parts)


def check_stream(stdout: str, stderr: str, hook_log: str, pinned_model: str) -> StreamVerdict:
    rows, bad = _parse(stdout)
    scanned = _non_answer_text(stderr, rows, bad)
    if _QUOTA.search(scanned):
        return StreamVerdict(Outcome.RATE_LIMITED, "quota-message", "", Usage.unknown(), 0, None)
    if _LOGIN.search(scanned):
        return StreamVerdict(Outcome.LOGIN_EXPIRED, "login-message", "", Usage.unknown(), 0, None)
    if bad:
        return _void("bad-json")
    if stderr.strip():
        return _void("stderr-not-empty")
    init = next((r.get("init") for r in rows if r.get("event") == "init"), None)
    if not isinstance(init, dict) or init.get("model") != pinned_model:
        return _void("model-mismatch")
    tools: dict[object, dict] = {}
    for row in rows:
        event = row.get("event")
        if event not in ALLOWED_EVENTS:
            return _void("event-off-list")
        if event != "step_update":
            continue
        update = row.get("step_update")
        if not isinstance(update, dict):
            return _void("event-off-list")
        if "subagent_info" in update:
            return _void("subagent")
        if update.get("step_type") == "tool" or "tool_info" in update:
            tools[update.get("step_index")] = update  # the last update of a step is its outcome
        elif update.get("step_type") not in PLAIN_STEPS:
            return _void("step-type-off-list")
    denied = 0
    if tools:
        hooked = _hook_entries(hook_log)
        if hooked is None:
            return _void("hook-log-bad")
        for index, update in tools.items():
            info = update.get("tool_info") if isinstance(update.get("tool_info"), dict) else {}
            name = info.get("name") or update.get("tool_name")
            if update.get("state") != "ERROR" or not info.get("error") or info.get("output"):
                return _void("tool-not-denied")
            if (index, name) not in hooked:
                return _void("tool-no-hook-entry")
            denied += 1
    result = next((r.get("result") for r in rows if r.get("event") == "result"), None)
    if not isinstance(result, dict):
        return _void("no-result", denied)
    if result.get("status") != "SUCCESS":
        return _void("status-not-success", denied)
    response = result.get("response")
    if not isinstance(response, str) or not response.strip():
        return _void("empty-answer", denied)
    seconds = result.get("duration_seconds")
    return StreamVerdict(
        None, "", response, _usage(result.get("usage")), denied,
        float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else None,
    )
