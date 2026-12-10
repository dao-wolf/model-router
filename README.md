# model-router

A small router that is meant to send one task to one or more AI models (for example Claude, Gemini, ChatGPT's Codex or a local model) by a routing policy: `Primary` with a fallback list, `EqualSplit` across plans, or `FanOut` to every listed model. Its purpose: more capability, spreading load and cost, and more capacity, so that agent work can run on any model, vendor or harness. Which adapters exist is listed in the design record.

Status: slice 0 (this repo, the design record, the glossary and the privacy gate). No router code yet. Slice 1 adds the zone check, the first outside-model adapter and the usage log.

## Rules
- Built for one person's own use. Each adapter runs the vendor's official, unmodified command-line tool on the user's own login. The licence lets you use the code as you like, but each vendor's terms still bind you: read [`docs/terms-note.md`](docs/terms-note.md). The router never reads, stores or passes on a login token, and no keys go in this repo.
- Deny by default: only text from a public zone, or a made-up trial text, may go to an outside model.
- Every run that sends text to an outside model needs the user's go: asked on the terminal, or a one-time approval the user made in advance.
- Your zone map, logs and settings stay outside this repo and are passed in by configuration. `tests/fixtures/zone-map.example.json` is made up.

## Read first
- [`docs/adr/0001-founding-decisions.md`](docs/adr/0001-founding-decisions.md): the founding decisions, bounded contexts, invariants and open questions.
- [`docs/glossary.md`](docs/glossary.md): the domain language.

## Tests
Python 3.11 or later, standard library only.

```bash
python3 -B -m unittest discover -s tests
```

## Privacy gate
`scripts/privacy_gate.py` stops personal data reaching this public repo: email addresses, home paths and common secrets, plus an optional personal deny-list that lives outside the repo (`MR_PRIVACY_DENYLIST`, default `~/.config/model-router/privacy-denylist.txt`, one term per line). Run it with `python3 scripts/privacy_gate.py`, or `--generic-only` without a deny-list. `sh scripts/install-hooks.sh` runs it on every commit and needs a deny-list; without one, use `sh scripts/install-hooks.sh --generic-only`.

## Licence
Apache-2.0. See [LICENSE](LICENSE).
