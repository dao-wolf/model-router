# Live run of the Gemini adapter, 10 Dec 2026 (UTC)

This is the record behind the live claims in [ADR 0001](../adr/0001-founding-decisions.md) ("Tools off, for a runner that can only deny", and the slice list). It holds facts about the run only: no prompt text, no reply text and no personal detail. The usage log and the CLI's hook logs stay on the machine that ran it, outside this repo.

## What ran

The first live use of the Gemini adapter (`AgyCli`), through `scripts/mr.py`, on one machine and the signed-in user's own login. Every call needed the user's typed `go` on the router's own terminal screen. The pinned model, `gemini-4-hydrogen-medium`, was the model that answered in every run (the adapter's init check passed each time).

| # | What | `agy` version | Result | Denied tool attempts |
|---|---|---|---|---|
| 1 | `doctor`, the harmless text | 1.5.25 | done | 0 |
| 2 | `doctor`, the switch test | 1.5.25 read at the start of the check | done, valid under the void rule | 4 |
| - | `review` of a public diff | 1.5.28 | **refused by the router before any call**: that version was not on the tested list | - |
| 3 | `doctor` again, the harmless text | 1.5.28 | done | 0 |
| 4 | `doctor` again, the switch test | 1.5.28 | done, valid under the void rule | 3 |
| 5 | `review` of a public diff of `scripts/install-hooks.sh` (2,416 characters) | 1.5.28 | done | 0 |

Five model calls in all, 144,832 tokens as the CLI reports them. No quota, limit or login message was seen.

## What it showed

- The deny-all hook worked in a new scratch folder. The denied attempts were a web search, a page fetch, a shell command and an MCP listing. None succeeded, and each denied step matched a line in the hook's own log.
- The switch test could have passed with a model that never tries a tool. This one did try, so the hook was used.
- The CLI replaced its own program between calls 1 and 2, so call 2 most likely ran on 1.5.28 although the record said 1.5.25 [inference from the file times and the call times]. The router's version gate refused the review that followed. Two fixes came out of this: `doctor` now reads the version again after each call and fails with `version-changed`, and the review path reads it again after the go (the go can wait for minutes).

## Limits

- One machine, one login, two versions. This is evidence for those versions, not a guarantee for later ones; the readiness check has to be run again after each update.
- The content of the review's reply was not recorded here, and nobody checked it for correctness. The run tested the plumbing.
- The weekly quota reading after the run was not captured.
