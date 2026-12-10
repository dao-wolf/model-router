# ADR 0001: Founding decisions for the model router

**Status: accepted. Revision 4, 10 Dec 2026 (UTC): first public edition.** The zone map is configuration passed in at run time, never stored in this repo (decisions 5 and 10).

## Context

- Purpose: route work to ChatGPT, Gemini, Claude and any other model, with a choice of one primary model or an equal spread, and room to build on that as use cases grow. So domain-driven design and clean architecture apply.
- Early trials: `codex exec` runs headless on a user's own login. In small trials on made-up texts, with every tool off, a second model found nothing that a first model had missed, so "a second model finds more" stays a hypothesis. Spreading work across plans needs no proof of better answers.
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
| 2 | Build or adopt | Build a small core; each model is an adapter behind one port; one adapter slot is kept for an API gateway later | No candidate found runs subscription CLIs and refuses restricted text. The policy logic is our domain | A gateway such as LiteLLM or OpenRouter as the core; subscription-token proxies |
| 3 | Runtime | Python 3.11 or later, standard library only, no framework, no downloads | Same as ai-hc2. Nothing to install; a small attack surface | A framework that wants to own the loop |
| 4 | Model access | Each adapter runs the vendor's official, unmodified CLI as a subprocess, on the user's own login. The router never reads, stores or passes on a login token. It is for personal use only, not a service for others. See `docs/terms-note.md` | Routing requests through someone's subscription credentials on their behalf, or reusing their tokens in third-party software, is what some vendors' terms restrict (see `docs/terms-note.md`). The router takes the cautious reading: it only runs the vendor's own tool, as the signed-in user, for that user | Proxies that reuse login tokens; an SDK on a subscription login |
| 5 | Data zones | **Deny by default.** A refusal runs before any adapter, and only a `PermittedAssignment` from the zone check can reach a `ModelPort`. A source may go out only if it sits in a folder the zone map lists as public, or as internal for a destination whose configuration allows internal. Everything else is refused: unmapped folders, excluded folders, held-back names, a front-matter `zone: restricted` (only the `zone:` key is read; any doubt means restricted), paths outside the configured root (symlinks and `..` are resolved first, case-folded, and refused if they land outside the root or in an excluded folder), and a zone map that is missing, unreadable or of an unknown version. Pasted text has no zone, so it is refused for outside models, unless it comes from the router's own made-up trial texts. Which destinations may receive internal text is configuration; the default allows none | A model must not decide who sees what; a missing or doubtful answer must fail closed | Allow by default; a warning instead of a refusal; a model deciding the zone |
| 6 | Tools off | The domain has one idea, `ToolsOff`; each adapter translates it into its CLI's flags. **Before** a session of runs, the adapter's switch test sends a prompt that asks for a web search, a shell command and an app call, and passes only if no tool event appears. The switch test uses only the router's own made-up text, and it also waits for the go (decision 8). During a run, any event outside the adapter's allowed list, including an unknown event type, voids the reply. A void reply is discarded, never stored. An adapter whose CLI cannot turn all tools off is refused (invariant 8) | A CLI may reach for tools unprompted. A void after the fact protects the score, not the data, so the switch test comes first | Checking only after the call; trusting a CLI update to keep honouring old flags |
| 7 | Call log | Append-only JSONL: an intent line before each call (task id, assignment) and an outcome line after it; time, use case, policy, model, `ToolsOff` proof, token counts (or `unknown`), outcome. The text is never logged: only its length and a keyed hash (the key kept outside any repo). The log and any stored replies live outside git. A run that cannot write the log is refused | Cost evidence without a second copy of content; write-ahead lines survive a crash; a bare hash of short text could be guessed | Logging prompts and replies; a plain hash |
| 8 | Who presses go | The router itself asks on the terminal, showing destination, zone, size and policy, and refuses to run unattended unless a one-time approval file made by the user's own command exists. Until a later ADR says otherwise, that is every run that sends text to an outside model. Later, maybe: a go per session or per budget ("up to N calls, public zone") | The check lives in the router, not in a convention that an agent or an allowlist can satisfy | A go that lives only in a chat or a permission prompt |
| 9 | What each model may do | A list of allowed models, and a catalogue of what each runner can do (models, effort levels, whether its tools can be turned off). A task that asks for something outside it is refused before dispatch. A readiness check per adapter proves that headless mode works, before any real run. No keys in committed config | Ideas from community routers: allowed models, no keys in committed config, a `doctor` check, a per-runner catalogue. A CLI update can change behaviour overnight | Trusting a CLI to behave as it did last time |
| 10 | Public repo hygiene | Apache-2.0, matching ai-hc2. A privacy gate (`scripts/privacy_gate.py`) runs in the tests and, once `scripts/install-hooks.sh` is run, on every commit. Test fixtures are made up; the real zone map, deny-list, logs and settings are passed in by configuration and never committed. Domain and docs say "zone map" and "folder"; any tool-specific notes format stays inside an adapter | A public repo cannot be taken back after a push, so the gate runs before, not after | A private repo with a public mirror |

## Bounded contexts

| Context | Owns | Main types (the language) |
|---|---|---|
| **Routing** | Which models run a task, and how; the life of one run | `Task`, `UseCase`, `RoutingPolicy` (`Primary` with an optional ordered fallback list, `EqualSplit`, `FanOut`), `Assignment`, and the `Run` aggregate with a closed `Outcome` (refused, done, void, timed out, rate-limited, login expired, not ready, cancelled) and a rule for partial results under `FanOut` |
| **Data zones** | Whether a text may go to a destination | `Zone` (public, internal, restricted), `ZoneMap`, `Source` (a resolved path, or a made-up trial text), `Destination` (vendor, plan, and `data_use`: trains, does not train, unknown), `ZoneRule`, `Refusal`, `PermittedAssignment` (only this context can make one) |
| **Model access** | One call to one model, with its tools off | `ModelId`, `AllowedModels`, `RunnerCapabilities` (including `can_turn_all_tools_off`), `ToolsOff`, `ModelCall`, `ModelReply` (carries the zone of its task), `Usage`, `VoidReply` |
| **Usage** | What each call cost | `CallRecord`, `AllowanceReading`; the append-only log |
| **Evaluation** | Blind comparison of replies | `BlindedReply`, `Key`, `Score`, `Verdict` (moves in at a later slice) |

"Equal distribution" has two possible meanings, and the model treats them as two policies:
- **`EqualSplit`:** tasks are shared out evenly across the listed models, round robin, for example to spread use across allowances. Each task goes to one model.
- **`FanOut`:** every listed model gets the same task, for second opinions and comparison.

Sharing work across plans (`Primary` and `EqualSplit`) comes first; `FanOut` follows.

## Context map

- **Routing → Data zones** (customer and supplier; zones decide, routing obeys). Every `Assignment` is checked before any call. A `Refusal` ends the task.
- **Routing → Model access** through the `ModelPort`. Routing never names a vendor.
- **Model access → Usage** by a domain event, `CallCompleted`.
- **Model access → Evaluation:** replies go to blinding and scoring. Evaluation has its own model of a reply, with no author field.
- **Use cases** (red-team review, six-hats review, synthetic-user check, code review) are named policy choices, so a new use case is mostly data. Combining several replies (a consensus table, a finder and a verifier) needs code, and lives in Evaluation.
- **Taint:** a reply carries the zone of its task. A later task built from replies takes the strictest zone of its parts, so a reply can't carry internal text out by being pasted back in.

## Ports and adapters

| Port (owned by the use cases) | Adapters |
|---|---|
| `ModelPort.run(permitted) -> ModelReply` | `AntigravityCli` (`agy -p`, the vendor's headless mode, once a switch test passes). `CodexCli` (`codex exec`, with its search, apps and shell switches off, read-only sandbox, run in an empty scratch folder): planned, and not shipped until the vendor-terms question in `docs/terms-note.md` is settled. `ClaudeCli`: off until an isolation spike proves which instructions, memory and settings still load with the candidate flags. Later: a local-model adapter, which calls an OpenAI-compatible local endpoint, and a gateway |
| Child environment (adapter rule) | Built from an allowlist (`PATH`, `HOME`, `LANG`, `TERM`, plus the variables each CLI needs to run, but never one that holds a credential for another service), never from the parent environment. The CLI's own sign-in store is used as it is; the router does not read it. A test checks that a canary such as `AWS_SECRET_ACCESS_KEY` never reaches the child. Subprocess argument lists only, never `shell=True`, with a timeout and a kill |
| `ZoneSource.zone_of(path) -> Zone` | Reader for the configured zone map; a fake in tests, with a made-up map as its fixture |
| `UsageLog.append(CallRecord)` | JSONL file; a fake in tests |
| `Clock` | System clock; a fake in tests |
| `ReadinessCheck.check(runner) -> Ready or NotReady(reason)` | One per CLI adapter: the CLI is present, its version is the one tested, a harmless headless call returns, and a switch test shows no tool step. Its result is logged |

The vendor lessons (flags, JSON event names, header checks) live only in adapters. That is the anti-corruption layer: a CLI change touches one adapter.

## Invariants, each to get a test written first

Slice 0 implements none of these yet; each is implemented, with its test first, in the slice that builds the code it governs.

1. A task holding restricted text gets a `Refusal` for every destination.
2. Internal text to a destination that isn't allowed gets a `Refusal`.
3. `Primary` names one model and an optional ordered fallback list; which outcomes trigger a fallback is decided in slice 1, and each fallback is its own assignment with its own zone check and go. `EqualSplit` and `FanOut` name two or more distinct models.
4. `ToolsOff` is always set. A reply with any event outside the adapter's allowed list, including an unknown event type, becomes a `VoidReply` and is discarded.
5. A `CallRecord` always has a model and token counts, or an explicit `unknown`. It never holds the text.
6. A `BlindedReply` carries no author.
7. Running the same task twice gives the same `Assignment` under `Primary` and `FanOut`, and the next one in turn under `EqualSplit`, with the turn kept in the log so a crash doesn't skip or repeat a model.
8. An assignment to a model outside `AllowedModels`, or asking for something its `RunnerCapabilities` lack (for example tools off on a CLI that can't turn them off), is refused before dispatch.
9. No adapter runs unless its last `ReadinessCheck` was `Ready` for the CLI version now installed. The version is read again just before dispatch, and a change says plainly "not ready: version changed", with the one command that fixes it.
10. The zone of a `Source` is the strictest of: its folder in the zone map, its front-matter `zone:`, the excluded folders, the held-back names rule (any path containing a held-back name is refused), and "unmapped, unreadable, outside the root, a symlink or `..` that resolves outside, or a zone map of an unknown version means refuse". Each case gets one test, using the made-up zone map in `tests/fixtures/` as its fixture.
11. A `ModelReply` carries its task's zone. A task built from replies takes the strictest zone of its parts.
12. A `Run` ends in exactly one `Outcome` from the closed list. Under `FanOut`, a failed model gives a partial result that is labelled as partial, never a silent gap. The intent line is written before the call, so a crash neither skips nor repeats a model; a file lock guards the `EqualSplit` turn.

## Slices

- **Slice 0:** this repo: the design record, the glossary, the privacy gate.
- **Slice 1:** the zone check, the first outside-model adapter and the usage log.
- Later slices add further adapters (the next candidates are `CodexCli`, once its terms question is settled, and a local-model adapter), then evaluation. Each slice is the smallest useful version.

## Consequences

- 🟢 New models arrive as adapters; new use cases arrive as policy data.
- 🔴 We maintain the CLI adapters. Each CLI release can add tool routes, so every adapter keeps a switch test and the void rule.
- 🔴 Scripted use of a personal login is a terms question. See `docs/terms-note.md`. The router stays personal, runs the official binaries, and asks for a go per run until a later ADR decides otherwise.
- 🔵 The benefit of a second model is still unproven. The router makes later trials cheap; it doesn't prove the case.

## Open questions

1. Internal text: may any outside model receive it, and which? (Default: none.)
2. Should a go cover a session or a budget, rather than one run?
