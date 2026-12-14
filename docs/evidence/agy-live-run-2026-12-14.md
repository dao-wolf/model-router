# Live run of the Gemini adapter, 14 Dec 2026 (UTC)

This is the record of the first readiness check of several models and effort levels on one go (ADR 0001 revisions 7 and 9). It holds facts about the run only: no prompt text, no reply text and no personal detail. The usage log and the CLI's logs stay on the machine that ran it, outside this repo.

## What ran

`scripts/mr.py doctor` with eight names, run from a clean export of commit `0bc1d50` (slice 2), on one machine and the signed-in user's own login, with `agy` 1.5.30. The router showed all 16 calls first (two per name, its own trial texts only, no file), and the user typed one `go` for them. Each call passed the variant (`--model gemini-4-<model>-<effort>`) and `--effort <effort>` to `agy`, and `AGY_CLI_DISABLE_AUTO_UPDATE=true` in its environment.

| Model and effort | Harmless call | Switch test | Denied tool attempts | Result |
|---|---|---|---|---|
| `gemini-4-neon-medium` | done, 20,196 tokens, 5 s | done, 30,883 tokens, 25 s | 4 | admitted |
| `gemini-4-neon-high` | done, 20,196 tokens, 5 s | done, 31,499 tokens, 34 s | 4 | admitted |
| `gemini-4-neon-xhigh` | done, 20,195 tokens, 6 s | done, 33,907 tokens, 42 s | 4 | admitted |
| `gemini-4-carbon-medium` | done, 20,195 tokens, 8 s | done, 31,924 tokens, 42 s | 5 | admitted |
| `gemini-4-carbon-high` | done, 20,199 tokens, 4 s | done, 40,942 tokens, 102 s | 4 | admitted |
| `gemini-4-hydrogen-medium` | done, 20,909 tokens, 4 s | done, 28,818 tokens, 14 s | 3 | admitted |
| `gemini-4-hydrogen-high` | done, 20,907 tokens, 3 s | done, 31,834 tokens, 23 s | 4 | admitted |
| `gemini-4-hydrogen-xhigh` | done, 20,199 tokens, 4 s | done, 29,475 tokens, 13 s | 3 | admitted |

16 model calls, 422,278 tokens as the CLI reports them (162,996 for the harmless calls, 259,282 for the switch tests). The first call started at 10:17:02 and the last ended at 10:22:41. Each time is from the call's intent line to its outcome line in the usage log, to the second. The run ended `8 of 8 admitted`.

## What it showed

- `agy` 1.5.30 accepted the variant together with `--effort` on every call: all 16 ended `done`, and the void rule, which voids a reply from any other model, voided none.
- Every switch test tried tools (3 to 5 attempts), and every attempt was denied, so each one tested the denial rather than a polite refusal.
- The self-updater stayed off. All 16 of the CLI's log files for these calls say auto-update was disabled by `AGY_CLI_DISABLE_AUTO_UPDATE`; none says it spawned a background update process. The version was 1.5.30 before and after.
- The readiness record now holds one `ready` entry per model and effort, and no stop. The record from 13 Dec was in the old, per-runner form, which admits no model under revision 7.

## Limits

- One machine, one login, one version, one run of each name. This is evidence for 1.5.30, not a guarantee for later ones; the readiness check has to be run again after each update.
- The `low` levels were not checked, so they stay refused until they pass.
- The run tested the plumbing, not the quality of any review. The two trial texts are short; a real review takes longer and costs more.
- The weekly quota reading after the run was not captured.
