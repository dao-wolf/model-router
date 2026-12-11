# model-router

A small router that is meant to send one task to one or more AI models (for example Claude, Gemini, ChatGPT's Codex or a local model) by a routing policy: `Primary` with a fallback list, `EqualSplit` across plans, or `FanOut` to every listed model. Its purpose: more capability, spreading load and cost, and more capacity across models. Which models can be reached depends on each vendor's terms: see [`docs/terms-note.md`](docs/terms-note.md). The design record lists the planned adapters; one is built so far (Gemini, through Google's Antigravity CLI, `agy`). Claude would go through its own CLI and ChatGPT through the Codex CLI; neither is built, and each waits on its vendor's terms.

Status: slice 1. One command sends one public text file to one outside model (Gemini, through its official command-line tool) for code review, refuses anything else before any call, asks for your typed go, and logs the call without its text. `Primary` routing only, with no fallback: a failure stops and reports. Google's pages permit running the unmodified CLI in headless mode, through its supported interfaces; whether this router's use of it is within Google's terms is unresolved (see the terms note). More adapters (a local model, ChatGPT's Codex) and the other policies come in later slices.

## Rules
- Built for one person's own use. Each CLI adapter runs the vendor's official, unmodified command-line tool on the user's own login (a local-model or gateway adapter, when built, follows its own rules). The code is licensed under Apache-2.0 (see [LICENSE](LICENSE)); the licence covers this code only, not the vendors' tools or terms, so read [`docs/terms-note.md`](docs/terms-note.md). The router never reads, stores or passes on a login token, no credential variable enters a tool's environment, and no keys go in this repo.
- Deny by default: only text from a public zone, or a made-up trial text, may go to an outside model. (A destination that is configured to take internal text may also receive it; the default allows none. See ADR decision 5 and open question 1.)
- Every call that sends text to an outside model needs the user's typed go on a terminal. An approval made in advance, for unattended use, is designed but not built (ADR open question 3).
- Your zone map, logs and settings stay outside this repo and are passed in by configuration. `tests/fixtures/zone-map.example.json` is made up.

## Read first
- [`docs/adr/0001-founding-decisions.md`](docs/adr/0001-founding-decisions.md): the founding decisions, bounded contexts, invariants and open questions.
- [`docs/glossary.md`](docs/glossary.md): the domain language.
- [`docs/evidence/agy-live-run-2026-12-10.md`](docs/evidence/agy-live-run-2026-12-10.md): the record of the first live run of the Gemini adapter.

## Use
Needs Python 3.11 or later (standard library only) and the vendor's tool, signed in. Your zone map, allowed models, hash key, usage log and readiness record live outside this repo (`~/.config/model-router/` and `~/.local/state/model-router/`, or `MR_CONFIG_DIR` and `MR_STATE_DIR`). The zone map is the made-up `tests/fixtures/zone-map.example.json` plus an absolute `root`, saved as `zone-map.json` in your configuration folder (or `MR_ZONE_MAP`).

```bash
python3 -I -B scripts/mr.py doctor            # two live calls, each on your typed go; run once, and again after the tool updates
python3 -I -B scripts/mr.py review path/to/change.diff
```

A diff to review must be saved as a file inside a folder your zone map lists as public. Anything else is refused before any call: restricted or internal text, unmapped or excluded folders, held-back names, paths outside the root, links that lead out, pasted text, a missing or unknown zone map.

## Tests
```bash
python3 -I -B -m unittest discover -s tests -t .
```

## Privacy gate
`scripts/privacy_gate.py` helps catch personal data before it reaches this public repo. It checks for email addresses, home paths and three secret shapes only (AWS access key ids, GitHub tokens and private-key headers; other vendors' keys are not recognised), plus an optional personal deny-list that lives outside the repo (`MR_PRIVACY_DENYLIST`, default `~/.config/model-router/privacy-denylist.txt`, one term per line). Run it with `python3 scripts/privacy_gate.py`, or `--generic-only` without a deny-list. `sh scripts/install-hooks.sh` installs a pre-commit and a commit-message hook that run it, and needs a deny-list; without one, use `sh scripts/install-hooks.sh --generic-only`. Client-side hooks can be skipped (`--no-verify`, merges and cherry-picks) and a fresh clone has none, so the gate is a safety net, not a guarantee.

## Licence
Apache-2.0. See [LICENSE](LICENSE).
