# Vendor terms note

Checked on 10 Dec 2026 (UTC). This is a reading by the project's author, not legal advice, and no vendor has approved this project. Terms change often, so read your own vendor's current terms before you use an adapter, and re-check when they change.

## What the router does, and does not do

- Each adapter runs the vendor's official, unmodified command-line tool on the signed-in user's own machine and login, for that user, for personal, ordinary use.
- It never reads, stores, copies or forwards a login token. It is not a service for anyone else and does not pool, share or resell access.
- Every run that sends text to an outside model needs the user's go: asked on the terminal, or a one-time approval the user made in advance (ADR decision 8). It is built for personal, ordinary use, not for bulk or service use.

## What each vendor's pages say

"Confidence" below means how sure we are of our own reading of the pages. It is never a statement that a vendor approves anything.

| Vendor | Pages read | What we noted | Our reading |
|---|---|---|---|
| Anthropic | [Claude Code, legal and compliance](https://code.claude.com/docs/en/legal-and-compliance); [Consumer Terms](https://www.anthropic.com/legal/consumer-terms); [Claude Code, authentication](https://code.claude.com/docs/en/authentication); [Usage Policy](https://www.anthropic.com/legal/aup); [Help Centre: Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) | The legal page bars third-party developers from routing requests through plan credentials and from collecting, storing or intermediating credentials, and says this does not "prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription". The Consumer Terms bar access "through automated or non-human means, whether through a bot, script, or otherwise" except where Anthropic explicitly permits it. Its docs describe `claude -p` for scripts and a subscription token for scripts, and its Help Centre says `claude -p` on a plan sign-in draws from plan limits. The Usage Policy (effective 8 Dec 2026) bars reselling or proxying access, "including services that route requests through consumer subscriptions". This project is a local dispatcher for one person's own signed-in tool, not a service, and keeps it that way. | Anthropic's own docs treat scripted `claude -p` on a plan sign-in as normal, which we read as probably the explicit permission the Consumer Terms ask for. No sentence says so, so this is our inference, and the plan limits assume "ordinary, individual usage". Medium confidence. |
| Google (Antigravity CLI) | [Antigravity terms](https://antigravity.google/terms); [FAQ](https://antigravity.google/docs/faq) | The terms list "using the Antigravity CLI in headless mode" among permitted uses, and the FAQ says running the unmodified CLI in headless mode (`agy -p`) "is permitted under our Terms of Service". The terms bar using its OAuth tokens in third-party software, acting as a raw model proxy, and pooling or reselling access. | Stated expressly for a person running the official CLI. We read this project's human-approved, one-run-at-a-time dispatch as within that, which is our inference, not a vendor statement. High confidence for the CLI, medium-high for this project. |
| OpenAI (Codex CLI) | [Codex authentication](https://developers.openai.com/codex/auth); [non-interactive mode](https://developers.openai.com/codex/noninteractive); [Terms of Use](https://openai.com/policies/terms-of-use/) | The docs describe `codex exec` and say it reuses the saved sign-in by default, and they steer automation to API keys. The Terms of Use bar "programmatically extracting data or Output". No page says how the two fit together. | Unclear. We make no claim that this use is permitted, and our confidence in even this reading is medium-low. |

## What this means for the design

- No token handling, anywhere. A change that would read or move a token needs a new ADR first.
- Personal use only, with a human go per call, until a later ADR decides otherwise.
- An adapter whose vendor's terms are unclear (today, OpenAI's) is not shipped until a later ADR says so.
- Keep wording about vendors factual: say what the tool does, not that a vendor approves it.
