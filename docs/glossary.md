# Glossary

The model router's domain language. Code, tests and docs use these words. Keep this file in step with the ADR's bounded contexts: `tests/test_glossary.py` checks it.

| Term | Meaning |
|---|---|
| Task | A text plus a use case, to be sent to one or more models |
| Use case | A named kind of work (red-team review, six-hats review, synthetic-user check, code review) with a default policy |
| Routing policy | The rule that turns a task into assignments: `Primary`, `EqualSplit` or `FanOut` |
| Assignment | One task given to one model |
| Zone | public, internal or restricted, from the zone map |
| Held-back name | A folder or file name (for example one marking material awaiting review) that makes any path containing it refused, whatever the zone map says |
| Zone map | The configured table from folders to zones, with its excluded folders and held-back names; passed in by configuration, never stored in this repo |
| Refusal | The decision that a task may not go to a destination |
| Tools off | The rule that a model may use none of its own tools; each adapter turns it into its CLI's flags |
| Void reply | A reply that shows any event outside the adapter's allowed list; it is discarded and doesn't count |
| Run | One task's journey through the router, from check to outcome |
| Permitted assignment | An assignment that has passed the zone check; the only thing an adapter accepts |
| Destination | Where a call goes: vendor, plan, and whether that plan trains on input |
| Call record | One line in the usage log: who ran what, with which settings and tokens |
| Allowed models | The list of models the router may use at all |
| Runner capabilities | What one CLI can do: its models, effort levels, and which of its tools can be turned off |
| Readiness check | A test that proves a CLI works headless, with its tools off, at the version installed, before any real run |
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
