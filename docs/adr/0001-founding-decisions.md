# ADR 0001: Founding decisions for the model router

**Status: accepted. Revision 10, 14 Dec 2026 (UTC): internal text is also refused if it holds a key or token shape.** The zone map is configuration passed in at run time, never stored in this repo (decisions 5 and 10).

Revision 10 change:
- Before internal text goes, `DenyListScreen` also counts the privacy gate's own secret shapes (AWS access key ids, GitHub tokens, private-key headers), using the gate's code rather than a copy. Any shape refuses the text before the go (`secret-found`), and the refusal gives a count, never the match. This check comes first and needs no deny-list. The gate's email and home-path checks are not applied to internal text.

Revision 9 change:
- The batch `doctor` of revision 7 ran live on `agy` 1.5.30: `gemini-4-neon` at medium, high and xhigh, `gemini-4-carbon` at medium and high, and `gemini-4-hydrogen` at medium, high and xhigh all passed both calls on one typed go, and the self-updater stayed off (recorded in [`docs/evidence/agy-live-run-2026-12-14.md`](../evidence/agy-live-run-2026-12-14.md)). The `low` levels are not checked, so they stay refused.

Revision 8 changes (slice 3):
- Open question 1 is answered for one runner. The Gemini runner (`agy`) may receive internal text, for example files from private repos copied into a folder the user's zone map marks internal, but only when the user's own `internal-text.json` lists it. The default is no runner, and restricted text still never goes.
- Before internal text goes, the whole prompt is checked against the user's private deny-list with the privacy gate's own matching (`DenyListScreen`). Any hit, a missing or empty list, or a list that cannot be read refuses the text before the go. The refusal says how many terms matched, never which, and no term is logged.
- The check runs inside `permit`, the only maker of a `PermittedAssignment`, so no internal text can reach a model without it (invariant 13).

Revision 7 changes (slice 2):
- The user chooses the model (`--model`) and the effort level (`--effort`). The Gemini adapter offers `gemini-4-hydrogen`, `gemini-4-neon` and `gemini-4-carbon`, each with the levels `agy models` listed on 13 Dec 2026, and passes both to `agy` (`--model`, `--effort`). The reply must come from that variant, or it is void. By default the allowed list is every model the adapter offers.
- The readiness check is per model and effort level (invariant 9): `agy` names each level as a model variant of its own, and a pass admits only the variant checked. A quota or login message still stops every model of the runner, and only a pass lifts the stop. A saved result from before this revision keeps a stop but passes nothing.
- On a runner that can only deny its tools, the switch test passes only if at least one tool was tried and denied. A model that declines politely shows nothing about the denial, so it is not admitted.
- `doctor` takes a list of models and effort levels. It shows every call first (two per name, the router's own trial texts only), then asks for one typed go that covers exactly those calls, each sent at most once. It stops at the first quota or login message or a change of runner version, admits only what passes both calls, logs each call as before, and prints one line per name. This narrows decision 8 for readiness checks only; open question 2 stays open for real work.
- The adapter sets `AGY_CLI_DISABLE_AUTO_UPDATE=true` for every `agy` process it starts, which Google's troubleshooting page gives for turning off the self-updater. A version then changes only when the user updates the tool.
- The fix printed for an untested version names the code change that has to come first, and a missing file is reported as missing.

Revision 6 change:
- `agy` 1.5.30 is on the tested list after a live readiness check (recorded in [`docs/evidence/agy-live-run-2026-12-13.md`](../evidence/agy-live-run-2026-12-13.md)). Text below that names 1.5.25 and 1.5.28 records the 10 Dec 2026 runs.

Revision 5 changes, each found while building slice 1 (10 Dec 2026):
- `ZoneSource` reads the file and returns its text with its zone from one read (`read_zoned`), so a file cannot change between the check and the send.
- A runner that can only deny its tools, not remove them, may still satisfy decision 6: see "Tools off, for a runner that can only deny" below.
- The readiness record has three states: `ready`, `failed` and `stopped` (a quota or login message was seen).
- Wording corrected after a review of the public edition: vendor readings are shown as readings, not approvals (`docs/terms-note.md`); the child-environment rule names the CLI's own credential variables; the go is stated per call; the approval file is marked as designed, not built; the open questions below now record what slice 1 does and does not settle.
- Wording corrected after a second review: the go is described by what the code checks; `Primary` takes no fallback in slice 1; the adapter and the readiness check carry their real names (`AgyCli`, `check_readiness`); the live run has its own record under `docs/evidence/`; the version is read again after the go.

## Context

- Purpose: route work to ChatGPT, Gemini, Claude and any other model, with a choice of one primary model or an equal spread, and room to build on that as use cases grow. So domain-driven design and clean architecture apply.
- Informal early trials on made-up texts, not published here, suggested no gain from a second model, so "a second model finds more" stays a hypothesis. Spreading work across plans needs no proof of better answers.
- The sister project, [ai-hc2](https://github.com/dao-wolf/ai-hc2), holds no API keys and calls no model APIs itself. Hence a repo of its own for routing.
- Engineering rules this repo follows:
  - an ADR naming the bounded contexts before the first feature;
  - the domain's language in code and in `docs/glossary.md`;
  - invariants enforced in entities or value objects, with tests;
  - dependencies that point inwards;
  - each outside tool behind a port.

## Decisions

| # | Decision | Chosen | Why | Rejected |
|---|---|---|---|---|
| 1 | Home | A repo of its own, `model-router`, public, so that its design is open to review and to code-quality tooling. Anything personal stays outside it (decision 10) | Keeps the sister project's no-keys rule. A clean domain from day one | Inside ai-hc2 |
| 2 | Build or adopt | Build a small core; each model is an adapter behind one port; one adapter slot is kept for an API gateway later | We did not find one, when we looked on 10 Dec 2026, that runs subscription CLIs and refuses restricted text (we did not keep a list of what we examined, so treat this as a dated impression, not a survey). The policy logic is our domain | A gateway such as LiteLLM or OpenRouter as the core; subscription-token proxies |
| 3 | Runtime | Python 3.11 or later, standard library only, no framework, no downloads | Same as ai-hc2. Nothing to install; a small attack surface | A framework that wants to own the loop |
| 4 | Model access | Each CLI adapter runs the vendor's official, unmodified CLI as a subprocess, on the user's own login. A local-model adapter (an endpoint on this machine) reaches no vendor and a gateway adapter would need an API key; each follows its own rules, and any key stays outside git. The router never reads, stores or passes on a login token. It is for personal use only, not a service for others. See `docs/terms-note.md` | Routing requests through someone's subscription credentials on their behalf, or reusing their tokens in third-party software, is what some vendors' terms restrict (see `docs/terms-note.md`). The router takes the cautious reading: it only runs the vendor's own tool, as the signed-in user, for that user | Proxies that reuse login tokens; an SDK on a subscription login |
| 5 | Data zones | **Deny by default.** A refusal runs before any adapter, and only a `PermittedAssignment` from the zone check can reach a `ModelPort`. A source may go out only if it sits in a folder the zone map lists as public, or as internal for a destination whose configuration allows internal. Everything else is refused: unmapped folders, excluded folders, held-back names, a front-matter `zone: restricted` (only the `zone:` key is read; any doubt means restricted), paths outside the configured root (symlinks and `..` are resolved first, case-folded, and refused if they land outside the root or in an excluded folder), and a zone map that is missing, unreadable or of an unknown version. Pasted text has no zone, so it is refused for outside models, unless it comes from the router's own made-up trial texts. Which destinations may receive internal text is configuration; the default allows none. Internal text must also hold no key or token shape and no term from the user's private deny-list before it goes (revisions 8 and 10) | A model must not decide who sees what; a missing or doubtful answer must fail closed | Allow by default; a warning instead of a refusal; a model deciding the zone |
| 6 | Tools off | The domain has one idea, `ToolsOff`; each adapter translates it into its CLI's flags. **Before** a session of runs, the adapter's switch test sends a prompt that asks for a web search, a shell command and an app call, and passes only if no tool event appears. The switch test uses only the router's own made-up text, and it also waits for the go (decision 8). During a run, any event outside the adapter's allowed list, including an unknown event type, voids the reply. A void reply is discarded, never stored. An adapter whose CLI cannot turn all tools off is refused (invariant 8; for a CLI that can only deny tools, see "Tools off, for a runner that can only deny") | A CLI may reach for tools unprompted. A void after the fact protects the score, not the data, so the switch test comes first | Checking only after the call; trusting a CLI update to keep honouring old flags |
| 7 | Call log | Append-only JSONL: an intent line before each call (task id, assignment) and an outcome line after it; time, use case, policy, model, `ToolsOff` proof, token counts (or `unknown`), outcome. The text is never logged: only its length and a keyed hash (the key kept outside any repo). The log and any stored replies live outside git. A run that cannot write the log is refused | Cost evidence without a second copy of content; write-ahead lines survive a crash; a bare hash of short text could be guessed | Logging prompts and replies; a plain hash |
| 8 | Who presses go | The router itself asks on the terminal, showing destination, zone, size and policy. It refuses to run unless its input and its prompt output are both a terminal, and it goes only if the line typed is `go` (spaces around it are ignored); anything else cancels. Slice 1 builds only this typed go, once per call (a run is one call in slice 1). Revision 7 adds one go for a list of readiness checks, given after every call in the list is shown; it covers those trial-text calls only, each once. An unattended path through a one-time approval file is designed in outline but not built: see open question 3. Until a later ADR says otherwise, every call that sends text to an outside model needs a go. Later, maybe: a go per session or per budget ("up to N calls, public zone") | The check lives in the router, not in a chat message or a permission prompt. A pipe, a script or an unattended job cannot satisfy it. It cannot tell a person from a program that types into a terminal, so it guards against accident and unattended runs, not against a program that is given a terminal | A go that lives only in a chat or a permission prompt |
| 9 | What each model may do | A list of allowed models, and a catalogue of what each runner can do (models, the effort levels of each, whether its tools can be turned off). A task that asks for something outside it is refused before dispatch. A readiness check per adapter proves that headless mode works, before any real run. No keys in committed config | Ideas from community routers: allowed models, no keys in committed config, a `doctor` check, a per-runner catalogue. A CLI update can change behaviour overnight | Trusting a CLI to behave as it did last time |
| 10 | Public repo hygiene | Apache-2.0, matching ai-hc2. A privacy gate (`scripts/privacy_gate.py`) runs in the tests and, once `scripts/install-hooks.sh` is run, in a pre-commit and a commit-message hook. Git can skip those hooks (`--no-verify`, a merge, a cherry-pick) and a fresh clone has none, so the gate helps catch leaks and does not close the path. It checks for email addresses, home paths, three secret shapes (AWS access key ids, GitHub tokens, private-key headers) and the owner's own deny-list. Test fixtures are made up; the real zone map, deny-list, logs and settings are passed in by configuration and never committed. Domain and docs say "zone map" and "folder"; any tool-specific notes format stays inside an adapter | A public repo cannot be taken back after a push, so the gate runs before, not after | A private repo with a public mirror |

## Bounded contexts

| Context | Owns | Main types (the language) |
|---|---|---|
| **Routing** | Which models run a task, and how; the life of one run | `Task`, `UseCase`, `RoutingPolicy` (`Primary` with an optional ordered fallback list, `EqualSplit`, `FanOut`), `Assignment`, and the `Run` aggregate with a closed `Outcome` (refused, done, void, timed out, rate-limited, login expired, not ready, cancelled) and a rule for partial results under `FanOut` |
| **Data zones** | Whether a text may go to a destination | `Zone` (public, internal, restricted), `ZoneMap`, `Source` (a resolved path, or a made-up trial text), `Destination` (vendor, plan, and `data_use`: trains, does not train, unknown), `ZoneRule`, `Refusal`, `DenyListScreen`, `PermittedAssignment` (only this context can make one) |
| **Model access** | One call to one model, with its tools off | `ModelId`, `Effort`, `AllowedModels`, `RunnerCapabilities` (including `can_turn_all_tools_off`), `ToolsOff`, `ModelCall`, `ModelReply` (carries the zone of its task), `Usage`, `VoidReply` |
| **Usage** | What each call cost | `CallRecord`, `AllowanceReading`; the append-only log |
| **Evaluation** | Blind comparison of replies | `BlindedReply`, `Key`, `Score`, `Verdict` (moves in at a later slice) |

"Equal distribution" has two possible meanings, and the model treats them as two policies:
- **`EqualSplit`:** tasks are shared out evenly across the listed models, round robin, for example to spread use across allowances. Each task goes to one model.
- **`FanOut`:** every listed model gets the same task, for second opinions and comparison.

Sharing work across plans (`Primary` and `EqualSplit`) comes first; `FanOut` follows.

## Context map

- **Routing → Data zones** (customer and supplier; zones decide, routing obeys). Every `Assignment` is checked before any call. A `Refusal` ends the task.
- **Routing → Model access** through the `ModelPort`. Routing never names a vendor.
- **Model access → Usage:** in slice 1 the `RunTask` use case writes both lines straight through the `UsageLog` port (an intent line before the call, an outcome line after it). A `CallCompleted` domain event is not built; see open question 4.
- **Model access → Evaluation:** replies go to blinding and scoring. Evaluation has its own model of a reply, with no author field.
- **Use cases** (red-team review, six-hats review, synthetic-user check, code review) are named policy choices, so a new use case is mostly data. Combining several replies (a consensus table, a finder and a verifier) needs code, and lives in Evaluation.
- **Taint:** a reply carries the zone of its task. A later task built from replies takes the strictest zone of its parts, so a reply can't carry internal text out by being pasted back in.

## Ports and adapters

| Port (owned by the use cases) | Adapters |
|---|---|
| `ModelPort.run(permitted) -> ModelReply` | `AgyCli` (the adapter for the Antigravity CLI, `agy -p`, the vendor's headless mode, once a switch test passes): built in slice 1. Google's pages permit running the unmodified CLI in headless mode, through its supported interfaces; whether this router's use of it is within the terms is unresolved (`docs/terms-note.md`). `CodexCli` (`codex exec`, with its search, apps and shell switches off, read-only sandbox, run in an empty scratch folder): planned, and not shipped until the vendor-terms question in `docs/terms-note.md` is settled. `ClaudeCli`: off until an isolation spike proves which instructions, memory and settings still load with the candidate flags, and until the vendor-terms question in `docs/terms-note.md` is settled. Later: a local-model adapter, which calls an OpenAI-compatible local endpoint, and a gateway |
| Child environment (adapter rule) | Built from an allowlist (`PATH`, `HOME`, `LANG`, `TERM`, plus a few variables a CLI needs to run), never from the parent environment. No variable that holds a credential for any service enters the child, the CLI's own token or API-key variables included; an allowlist entry that looks like a credential is refused. The CLI's own sign-in store is used as it is; the router does not read it. Tests check that canaries such as `AWS_SECRET_ACCESS_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` and `CODEX_API_KEY` never reach the child. Subprocess argument lists only, never `shell=True`, with a timeout and a kill |
| `ZoneSource.read_zoned(path) -> ZonedText` | Reader for the configured zone map; it reads the file once and returns its text with its zone, or a `Refusal`. A fake in tests, with a made-up map as its fixture |
| `DenyListScreen.secrets(text) -> int` and `hits(text) -> int` | `DenyListFile`: the privacy gate's secret shapes, then the user's private deny-list, kept outside the repo (its path from `internal-text.json`, else where the privacy gate looks), matched by the privacy gate's own code in `scripts/privacy_gate.py`. It returns a count, never a term, reads the list afresh on each check, and refuses when there is no usable list. A fake in tests |
| `UsageLog.append(CallRecord)` | JSONL file; a fake in tests |
| `Clock` | System clock; a fake in tests |
| `ReadinessStore.last(runner_id, model, effort)` and `save(record)`: the record of the last check of a model at one effort level, or the runner's stop. The check itself is the use case `check_readiness` (in `app/doctor.py`), which runs against any `ModelPort` | `JsonReadinessStore`, a file outside the repo; a fake in tests. The check, for each CLI adapter: the CLI is present, its version is one that was tested, a harmless headless call returns, and a switch test shows no tool step that succeeded. The version is read again after each call, and a change fails the check (`version-changed`). Each of its two calls is logged like any other call, and its result is saved as the readiness record |

The vendor lessons (flags, JSON event names, header checks) live only in adapters. That is the anti-corruption layer: a CLI change touches one adapter.

## Tools off, for a runner that can only deny

Some CLIs list tools they cannot remove. `RunnerCapabilities` records how tools are switched off: `removed` (the runner starts without them), `denied-and-voided` (every use is denied by a deny-all hook the adapter writes into its scratch folder, and the void rule below applies) or `none` (refused before dispatch). For `denied-and-voided`, the adapter's allowed list is:

- the events `init` (whose model is the pinned one), `step_update` and `result`, and the step types `user_input`, `agent_response` and `checkpoint`;
- a tool step, only if it ended in an error with no output **and** the hook's own log shows that exact attempt. Each is counted and reported.

Everything else voids the run: any other event or step type, a sub-agent, a tool step that succeeded or has no hook entry, a status other than success, anything on the error stream, a model other than the pinned one. The switch test also needs at least one tool step that was tried and denied (revision 7): a model that declines without trying has not tested the denial. A quota, limit or login message wins over a void: it is reported as such and stops the runner until the readiness check is run again. If that stop cannot be saved, the run still ends in its outcome and warns that later runs will not be refused; a readiness check that cannot save its result reports not ready. A void reply is discarded and carries no text.

What is and is not proven for the Antigravity CLI: as read on 10 Dec 2026, its documentation lists no flag that turns tools off. Slice 1 therefore relies on four layers: a deny-all hook in the scratch folder, the sandbox flag, the void rule and the readiness switch test (a prompt that invites a web search, a shell command, a page read and an MCP listing). Run live on 10 Dec 2026 on versions 1.5.25 and 1.5.28, every denied attempt was matched by a hook-log line and none succeeded (the run is recorded in [`docs/evidence/agy-live-run-2026-12-10.md`](../evidence/agy-live-run-2026-12-10.md)). That is evidence for those two versions on one machine, not a guarantee: the CLI can update itself between two commands (it did, on 10 Dec 2026, between the two checks), so the readiness check re-reads the version after each of its calls, and the router reads it before the go and again after it, just before dispatch. Deny rules in the CLI's own settings are not used.

## Invariants, each to get a test written first

Slice 1 implements invariants 1 to 5 and 8 to 11, and the one-outcome and intent-line parts of 12, each with tests; the rest (6, 7, and `EqualSplit` and `FanOut` in 3 and 12) wait for the slice that builds the code they govern. Invariant 3 in slice 1: `Primary` takes no fallback list, and a failed call stops and reports; a non-empty list is refused (`Refusal` with `bad-policy`) until a later slice decides which outcomes trigger a fallback.

1. A task holding restricted text gets a `Refusal` for every destination.
2. Internal text to a destination that isn't allowed gets a `Refusal`.
3. `Primary` names one model and, by design, an optional ordered fallback list. In slice 1 the list must be empty, and the code refuses any other; which outcomes will trigger a fallback is for a later slice to decide, and each fallback will be its own assignment with its own zone check and go. `EqualSplit` and `FanOut` name two or more distinct models.
4. `ToolsOff` is always set. A reply with any event outside the adapter's allowed list, including an unknown event type, becomes a `VoidReply` and is discarded.
5. A `CallRecord` always has a model and token counts, or an explicit `unknown` (always `unknown` on an intent line, which is written before the call). It never holds the text. Both the intent line and the outcome line are `CallRecord`s; the field `phase` tells them apart.
6. A `BlindedReply` carries no author.
7. Running the same task twice gives the same `Assignment` under `Primary` and `FanOut`, and the next one in turn under `EqualSplit`, with the turn kept in the log so a crash doesn't skip or repeat a model.
8. An assignment to a model outside `AllowedModels`, or asking for something its `RunnerCapabilities` lack (for example tools off on a CLI that can't turn them off), is refused before dispatch.
9. No model runs at an effort level unless the last `ReadinessCheck` of that model at that level was `Ready` for the CLI version now installed, and no stop stands against its runner. The version is read before the go and again after it, just before dispatch (the go can wait for minutes, and a CLI can update itself meanwhile). A change says plainly that the runner is not ready, with the one command that fixes it.
10. The zone of a `Source` is the strictest of: its folder in the zone map, its front-matter `zone:`, the excluded folders, the held-back names rule (any path containing a held-back name is refused), and "unmapped, unreadable, outside the root, a symlink or `..` that resolves outside, or a zone map of an unknown version means refuse". Each case gets one test, using the made-up zone map in `tests/fixtures/` as its fixture. The file is opened once (without following a final link), its type, link count and size are checked on that open file, and the zone and the text come from that one read; a file with more than one hard link is refused. What is not closed is in open question 5.
11. A `ModelReply` carries its task's zone. A task built from replies takes the strictest zone of its parts.
12. A `Run` ends in exactly one `Outcome` from the closed list. Under `FanOut`, a failed model gives a partial result that is labelled as partial, never a silent gap. The intent line is written before the call, so a crash neither skips nor repeats a model; a file lock guards the `EqualSplit` turn.
13. Internal text reaches a model only through a destination that allows it, and only after a `DenyListScreen` found no key or token shape (revision 10) and none of the user's private terms in the prompt; no screen, or an answer that is not a count, refuses. The screen reports a count, never a term (revision 8).

## Slices

- **Slice 0:** this repo: the design record, the glossary, the privacy gate.
- **Slice 1 (built, 10 Dec 2026):** the zone check, the `Run` aggregate, `Primary` routing without fallback, the Gemini adapter through `agy -p`, the usage log, the typed go, allowed models, runner capabilities and the readiness check. The core names no vendor; a made-up second adapter in the tests plugs into `ModelPort` unchanged. The Gemini adapter's tools-off switch test was run live on 10 Dec 2026 on agy versions 1.5.25 and 1.5.28 (see "Tools off, for a runner that can only deny"; the run is recorded in [`docs/evidence/agy-live-run-2026-12-10.md`](../evidence/agy-live-run-2026-12-10.md)).
- Later slices add further adapters (the next candidates are `CodexCli`, once its terms question is settled, and a local-model adapter), then evaluation. Each slice is the smallest useful version.

## Consequences

- Benefit: new models arrive as adapters; new use cases arrive as policy data.
- Cost: we maintain the CLI adapters. Each CLI release can add tool routes, so every adapter keeps a switch test and the void rule.
- Cost: scripted use of a personal login is a terms question, and for Google's tool the reading of this project's use is unresolved. See `docs/terms-note.md`. The router stays personal, runs the official binaries, and asks for a go per call until a later ADR decides otherwise.
- Note: the benefit of a second model is still unproven. The router makes later trials cheap; it doesn't prove the case.

## Open questions

1. Internal text: may any outside model receive it, and which? (Default: none.) Answered in revision 8 for `agy`: yes, where the user's `internal-text.json` lists it, after the deny-list check; restricted text never. Every other runner: none.
2. Should a go cover a session or a budget, rather than one run? (Revision 7: one go may cover a list of readiness checks, each call shown first. Real work still asks once per call.)
3. The unattended approval file (decision 8). Not built. If built, it must be bound to a digest of the exact text, the destination and an expiry; be single-use; be created only by a command that insists on a real terminal and refuses when stdin or stdout is not one; live in a private folder; and say plainly whether processes running as the same user are inside the trust boundary, because any such process could run that command. Until this is decided, no call is made without a typed go. (Slice 1 test: `test_without_a_terminal_it_refuses_rather_than_assuming_a_go`.)
4. `CallCompleted`. Should Model access publish a domain event that Usage listens to, or should the use case keep writing both log lines through the port, as slice 1 does? Slice 1's tests (`test_each_run_has_exactly_one_outcome_line`, `test_a_log_that_cannot_be_written_refuses_the_run_before_the_call`) cover the second form.
5. A race that remains in the zone check: a directory in the path could be swapped between resolving the path and opening the file. The final link is not followed, and the text and zone come from one open file, but the directories above it are resolved first and opened second. A directory file descriptor walk would close it.
6. Is the Antigravity CLI's tools-off arrangement (a hook, the sandbox, the void rule and a switch test) enough, or should the adapter be refused until the CLI documents a way to remove its tools?
7. Google's terms permit running the unmodified CLI in headless mode through its supported interfaces, and also ban repurposing the harness as a raw model proxy for an external agent loop or inference backend. Whether this router's tools-off, one-prompt use is inside that ban is unresolved (`docs/terms-note.md`).
