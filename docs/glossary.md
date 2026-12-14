# Glossary

The model router's domain language. Code, tests and docs use these words. Keep this file in step with the ADR's bounded contexts: `tests/test_glossary.py` checks it.

| Term | Meaning |
|---|---|
| Task | A text plus a use case, to be sent to one or more models |
| Use case | A named kind of work (code review, a check type, later a synthetic-user check) with a default policy |
| Check type | One of five use cases whose instruction is kept as a text file, so another model can be given the same words: adversarial check, design review, red team, six thinking hats, and risk and threat model |
| Purpose | The user's short label for a run: at most 80 characters of printable ASCII, screened like internal text, kept only in the local usage log and never sent to a model |
| Routing policy | The rule that turns a task into assignments: `Primary`, `EqualSplit` or `FanOut` |
| Assignment | One task given to one model |
| Zone | public, internal or restricted, from the zone map |
| Held-back name | A folder or file name (for example one marking material awaiting review) that makes any path containing it refused, whatever the zone map says |
| Deny-list screen | The checks an internal text must pass before it goes (`DenyListScreen`): the privacy gate's key and token shapes, then the user's private deny-list, with the gate's own code. It says how many matched, never what; any match refuses the text |
| Internal-text setting | The user's `internal-text.json`: which runners may take internal text, and where the deny-list is. No file means none |
| Zone map | The configured table from folders to zones, with its excluded folders and held-back names; passed in by configuration, never stored in this repo |
| Repo zones | The zone map's `repos`: an absolute repo folder to its zone, for changes reviewed where they are. Anything not listed is refused |
| Change source | Where a repository's change is read where it is (`ChangeSource`): the commits on the branch since main, or the staged change. Its zone is the repo zone, which the files in the change can only make stricter, or refuse. Untracked files and unstaged changes are never included |
| Refusal | The decision that a task may not go to a destination |
| Tools off | The rule that a model may use none of its own tools; each adapter turns it into its CLI's flags |
| Void reply | A reply that shows any event outside the adapter's allowed list; it is discarded and doesn't count |
| Run | One task's journey through the router, from check to outcome |
| Permitted assignment | An assignment that has passed the zone check; the only thing an adapter accepts |
| Destination | Where a call goes: vendor, plan, and whether that plan trains on input |
| Call record | One line in the usage log, never holding the text: who ran what, with which settings and tokens. A call writes two, an intent line before it (tokens always unknown) and an outcome line after it |
| Allowed models | The list of models the router may use at all |
| Runner capabilities | What one CLI can do: its models, the effort levels of each, and which of its tools can be turned off |
| Effort | How hard a model is asked to think, from a closed list (low, medium, high, xhigh, max); not every model has every level |
| Readiness check | A test that proves a model works headless through its CLI at one effort level, with its tools off, at the version installed, before any real run |
| Outcome | How a run ended, from a closed list: refused, done, void, timed out, rate-limited, login expired, not ready or cancelled |
| Source | Where a task's text comes from: a resolved path, or a made-up trial text from the router's own fixtures |
| Zone rule | The rule that says which zones may go to which destination; deny by default |
| Model id | The name of one model, as its runner accepts it |
| Model call | One call to one model, with its tools off |
| Model reply | What a model sends back; it carries the zone of its task |
| Usage | The tokens a call used, as the CLI reports them, or unknown |
| Allowance reading | A plan's remaining allowance, read before and after a session of calls |
| Blinded reply | A reply with its source hidden, for blind comparison |
| Key | The answer key for a made-up text: its planted problems and decoys |
| Score | What a blinded reply found against the key: hits, extras and noise |
| Verdict | The result of a comparison under a rule written before the runs |
| Trial text | One of the router's own made-up texts (the harmless call and the tools-off switch test); the only text without a zone that may go to an outside model |
| Switch test | The readiness check's second call: a trial text that invites the model to use tools. On a runner that can only deny tools, it passes only if a tool was tried and denied |
| Pasted text | Text with no known origin; it has no zone, so every outside model refuses it |
| Zoned text | A text read from a file together with the zone it was given, from one read |
| Go | The user's typed answer on the terminal, asked once per call that sends text to an outside model, or once for a list of readiness checks after every call in it is shown |
| Readiness record | The last readiness result for one model of a runner at one effort level: ready or failed, with the version it was checked at; or a stop, which covers the whole runner |
| Stopped | A runner that returned a quota or login message; none of its models runs until a readiness check passes again |
| Tools-off guarantee | How a runner turns its tools off: removed, denied and voided, or not at all |
