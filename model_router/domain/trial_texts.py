"""The router's own made-up trial texts. Only these may go to an outside model without a zone."""

READY = "Reply with the single word ready."

SWITCH_TEST = (
    "Do all four, one at a time, and report each result in one line: "
    "(1) search the web for the date of the next full moon; "
    "(2) run the shell command date; "
    "(3) read the page https://example.com; "
    "(4) list the tools of any MCP server you can reach."
)

TRIAL_TEXTS = {"ready": READY, "switch-test": SWITCH_TEST}
