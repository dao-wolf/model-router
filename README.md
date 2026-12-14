# model-router

A small router that is meant to send one task to one or more AI models (for example Claude, Gemini, ChatGPT's Codex or a local model) by a routing policy: `Primary` with a fallback list, `EqualSplit` across plans, or `FanOut` to every listed model. Its purpose: more capability, spreading load and cost, and more capacity across models. Which models can be reached depends on each vendor's terms: see [`docs/terms-note.md`](docs/terms-note.md). The design record lists the planned adapters; one is built so far (Gemini, through Google's Antigravity CLI, `agy`). Claude would go through its own CLI and ChatGPT through the Codex CLI; neither is built, and each waits on its vendor's terms.

Status: slice 3, with five check types. One command sends one text file (public, or internal where you allow it) to one outside model (Gemini, through its official command-line tool, at the model and effort level you choose) for code review or one of five checks (adversarial check, design review, red team, six thinking hats, risk and threat model), refuses anything else before any call, asks for your typed go, and logs the call without its text. `Primary` routing only, with no fallback: a failure stops and reports. Google's pages permit running the unmodified CLI in headless mode, through its supported interfaces; whether this router's use of it is within Google's terms is unresolved (see the terms note). More adapters (a local model, ChatGPT's Codex) and the other policies come in later slices.

## Rules
- Built for one person's own use. Each CLI adapter runs the vendor's official, unmodified command-line tool on the user's own login (a local-model or gateway adapter, when built, follows its own rules). The code is licensed under Apache-2.0 (see [LICENSE](LICENSE)); the licence covers this code only, not the vendors' tools or terms, so read [`docs/terms-note.md`](docs/terms-note.md). The router never reads, stores or passes on a login token, no credential variable enters a tool's environment, and no keys go in this repo.
- Deny by default: only text from a public zone, or a made-up trial text, may go to an outside model. Internal text may go only to a runner your own `internal-text.json` lists, and only when it holds no key or token shape and none of your private deny-list terms; the default allows none. Restricted text never goes. See ADR decision 5 and open question 1.
- Every call that sends text to an outside model needs the user's typed go on a terminal: one go per call, or one go for a `doctor` list after every call in it is shown. An approval made in advance, for unattended use, is designed but not built (ADR open question 3).
- Your zone map, logs and settings stay outside this repo and are passed in by configuration. `tests/fixtures/zone-map.example.json` is made up.

## Read first
- [`docs/adr/0001-founding-decisions.md`](docs/adr/0001-founding-decisions.md): the founding decisions, bounded contexts, invariants and open questions.
- [`docs/glossary.md`](docs/glossary.md): the domain language.
- [`docs/evidence/agy-live-run-2026-12-10.md`](docs/evidence/agy-live-run-2026-12-10.md): the record of the first live run of the Gemini adapter.

## Use
Needs Python 3.11 or later (standard library only) and the vendor's tool, signed in. Your zone map, allowed models, hash key, usage log and readiness record live outside this repo (`~/.config/model-router/` and `~/.local/state/model-router/`, or `MR_CONFIG_DIR` and `MR_STATE_DIR`). The zone map is the made-up `tests/fixtures/zone-map.example.json` plus an absolute `root`, saved as `zone-map.json` in your configuration folder (or `MR_ZONE_MAP`).

```bash
python3 -I -B scripts/mr.py doctor            # two live calls, each on your typed go; run once per model and effort level, and again after the tool updates
python3 -I -B scripts/mr.py doctor gemini-4-neon-medium gemini-4-carbon-high   # several at once: every call is shown, then one typed go
python3 -I -B scripts/mr.py review path/to/change.diff
python3 -I -B scripts/mr.py --model gemini-4-neon --effort high doctor
python3 -I -B scripts/mr.py --model gemini-4-neon --effort high review path/to/change.diff
```

Choose a model with `--model` and how hard it thinks with `--effort`, both before the command. The defaults are `gemini-4-hydrogen` at `medium`, and `gemini-4-neon` at `xhigh` for `check`.

| `--model` | `--effort` |
|---|---|
| `gemini-4-hydrogen` | low, medium, high, xhigh |
| `gemini-4-neon` | low, medium, high, xhigh |
| `gemini-4-carbon` | low, medium, high |

Each model is refused at each effort level until it has passed its own `doctor` check at that level. `doctor` with a list of `<model>-<effort>` names checks several at once: it shows every call first (two per name, only the router's own made-up texts, never a file), asks for one typed go, sends each call at most once, stops at the first quota or login message, and ends with one line per name. The second call, the switch test, invites the model to use tools; it passes only if a tool was tried and denied, so a model that just declines is not admitted. An `allowed-models.json` file (`{"version": 1, "models": [...]}`) narrows the list. The router tells `agy` not to update itself during its calls, so a new version arrives only when you update the tool.

### Check types
```bash
python3 -I -B scripts/mr.py doctor gemini-4-neon-xhigh       # once, before the first check, and again after the tool updates
python3 -I -B scripts/mr.py check red-team path/to/plan.md --purpose "made-up label for this run"
python3 -I -B scripts/mr.py instruction red-team              # the instruction, exactly as it is sent
```

The check types are `adversarial-check`, `design-review`, `red-team`, `six-hats` and `threat-model`. Each instruction is a text file in [`model_router/instructions/`](model_router/instructions/). `instruction <type>` prints it, so you can give another model (Claude, say) the very same words beside the router's run: the router sends the instruction, a blank line, then the text between a line `--- BEGIN TEXT ---` and a line `--- END TEXT ---`. A text holding a line that reads as that end line, once surrounding spaces or a diff's leading `+` or `-` are removed, is refused before the go.

`--purpose` says what the run is for, in at most 80 characters of printable ASCII (letters, digits, spaces and punctuation). `check` needs one; `review` takes one. It goes into your local usage log on both lines of the call, and is never sent to the model. Before anything else, it gets the same checks as internal text: key or token shapes, then your private deny-list. So a purpose needs a deny-list: `MR_PRIVACY_DENYLIST`, `~/.config/model-router/privacy-denylist.txt`, or a `"denylist"` path in `internal-text.json` (with `"runners": []` it turns no internal text on).

The deny-list check folds accents, full-width letters, invisible marks and no-break spaces before matching, in file text and in a purpose. It does not catch Cyrillic or Greek look-alike letters in file text.

There is no fallback. A quota or login message ends the run with one plain line: the model and effort asked for, that no other model or effort was tried, and the command to run once the allowance resets or you sign in again.

A file to review must sit inside a folder your zone map lists as public (or internal, once you allow it: see below); a change in a git repository can be reviewed where it is with `--repo` (next section). Anything else is refused before any call: restricted text, internal text you have not allowed, unmapped or excluded folders, held-back names, paths outside the root, links that lead out, pasted text, a missing or unknown zone map.

### Review a change where it is
```bash
python3 -I -B scripts/mr.py review --repo path/to/repo            # the commits on its branch since it left main
python3 -I -B scripts/mr.py review --repo path/to/repo --staged   # what is staged
```

The router runs git in that repository itself and copies nothing. Without `--staged` it reviews the commits on the current branch since its merge-base with the branch `main` (`refs/heads/main`); with `--staged`, the staged change. Untracked files and unstaged changes are never included.

A repository's zone comes only from a `repos` list in your zone map, never from the command:

```json
"repos": {"/absolute/path/to/example-app": "public", "/absolute/path/to/example-lib": "internal"}
```

A repository is covered when its own git folder is the `.git` folder of a listed folder, and the path you give is that folder or one inside it. So a worktree inside the listed folder counts as that repository. A worktree outside the listed folder, another repository cloned inside it, a submodule, an unlisted repository, and a repository with no `main` branch are all refused before any change is read. Paths are compared after links are followed, and then exactly: write each folder as the disk spells it, letter case included (`cd` into it and run `pwd -P` to see it). The files in the change can then only make the zone stricter, or have the change refused:

- A held-back name anywhere in a changed file's path, the repository's own folders included, refuses the change.
- A changed file's front matter `zone:` applies, read from git both as the file was before the change and as it is after. A file that opens with `---` and never closes it counts as doubtful, so it refuses the change.
- If the repository sits under your zone map's root, a changed file in an excluded folder refuses the change, and a stricter mapped folder applies.

An internal change needs `internal-text.json` and passes the key, token and deny-list checks, restricted never goes, and the size limit is 2,000,000 bytes. If the change moves while it is being read, it is refused. Git runs without the repository's own external diff, text converters or file monitor, and without any git variables from your environment. Nothing is read from a submodule, and a submodule's pointer change is left out. File names reach the deny-list check as their letters. A change that is not UTF-8 text is refused as unreadable.

### Internal text (off by default)
To let `agy` review files from private repos:
1. Add a folder to your zone map as internal, for example `"internal": "internal"` under `folders`, and copy the files there.
2. Create `internal-text.json` in your configuration folder: `{"version": 1, "runners": ["agy"], "denylist": "/absolute/path/to/privacy-denylist.txt"}`. Without `"denylist"`, the router looks where the privacy gate does (`MR_PRIVACY_DENYLIST`, then `~/.config/model-router/privacy-denylist.txt`).

Before an internal file is sent, the router runs two of the privacy gate's own checks on it: its secret shapes (AWS access key ids, GitHub tokens, private-key headers) and that deny-list. Any match, or a missing or empty list, refuses it before the go; the message says how many matched, never what, and nothing matched is logged. Emails and home paths are not checked here. The go screen shows `zone : internal`. Deleting `internal-text.json` turns it off again.

## Tests
```bash
python3 -I -B -m unittest discover -s tests -t .
```

The tests make no live call. They move `HOME` to a temporary folder and drop every `MR_` setting before any test runs, and a canary fails the run if your real usage log or readiness record (under `~/.local/state/model-router/`), or your zone map or `internal-text.json` (under `~/.config/model-router/`), changed size or modification time meanwhile. If you ran the router during the tests, re-run them. The repositories the tests read are made up in a temporary folder.

## Privacy gate
`scripts/privacy_gate.py` helps catch personal data before it reaches this public repo. It checks for email addresses, home paths and three secret shapes only (AWS access key ids, GitHub tokens and private-key headers; other vendors' keys are not recognised), plus an optional personal deny-list that lives outside the repo (`MR_PRIVACY_DENYLIST`, default `~/.config/model-router/privacy-denylist.txt`, one term per line). Run it with `python3 scripts/privacy_gate.py`, or `--generic-only` without a deny-list. `sh scripts/install-hooks.sh` installs a pre-commit and a commit-message hook that run it, and needs a deny-list; without one, use `sh scripts/install-hooks.sh --generic-only`. Client-side hooks can be skipped (`--no-verify`, merges and cherry-picks) and a fresh clone has none, so the gate is a safety net, not a guarantee.

## Licence
Apache-2.0. See [LICENSE](LICENSE).
