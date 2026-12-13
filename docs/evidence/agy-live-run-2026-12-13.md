# Live run of the Gemini adapter, 13 Dec 2026 (UTC)

This is the record behind adding `agy` 1.5.30 to the tested versions in [ADR 0001](../adr/0001-founding-decisions.md). It holds facts about the run only: no prompt text, no reply text and no personal detail. The usage log and the CLI's logs stay on the machine that ran it, outside this repo.

## What ran

The readiness check of the Gemini adapter (`AgyCli`), through `scripts/mr.py doctor`, on one machine and the signed-in user's own login. Each of its two calls needed the user's typed `go` on the router's own terminal screen. The model was pinned to `gemini-4-hydrogen-medium`.

| # | What | `agy` version | Result | Denied tool attempts | Tokens |
|---|---|---|---|---|---|
| - | `review` of a public diff, before the check | 1.5.30 | **refused by the router before any call**: the last passed check was for 1.5.28 | - | - |
| 1 | `doctor`, the harmless text | 1.5.30 | done | 0 | 20,903 |
| 2 | `doctor`, the switch test | 1.5.30 | done, valid under the void rule | 4 | 31,043 |

Two model calls, 51,946 tokens as the CLI reports them. The check ended `ready: agy 1.5.30 passed both checks`.

## What it showed

- The deny-all hook was used: the model tried a tool four times in the switch test, each attempt was denied, and the run was valid under the void rule, which voids a run with any tool step that succeeded.
- The CLI's version was the same before and after each call, which `doctor` reads again and checks.
- The router's own calls can start the CLI's updater. The CLI's log for the first call says it spawned a background update process; the log for the second says it skipped the check because the last one was under 15 minutes old. The updater reported that the CLI was already on the latest version.
- The CLI had replaced its own program on 12 Dec 2026, during a review run [inference from the file time and the call times]. Until this check passed, the router refused reviews on 1.5.30 (the table's first row).
- Google's release notes for [1.5.29](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.29) and [1.5.30](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.30), read on 13 Dec 2026: 1.5.30 changes how a `PreToolUse` hook that omits `decision` is treated, from deny to allow with the normal permission checks. This adapter's hook prints an explicit deny, so it should be unaffected [inference]. Neither page mentions a change to the sandbox flag or to the stream's event types. Nearby changes: 1.5.29 fixes headless (`-p`) streaming that could leak partial `<thought>` tags or drop reply text, and hardens file-permission and sandbox rules against symlinks; 1.5.30 fixes how `agy acp` reads its permission and sandbox settings.

## Limits

- One machine, one login, one version. This is evidence for 1.5.30, not a guarantee for later ones; the readiness check has to be run again after each update.
- The switch test would also pass with a model that never tries a tool. This one tried.
- The run tested the plumbing, not the quality of any review.
- The weekly quota reading after the run was not captured.
