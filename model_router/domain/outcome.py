"""The closed list of ways a run can end (ADR invariant 12)."""
from enum import Enum


class Outcome(Enum):
    REFUSED = "refused"
    DONE = "done"
    VOID = "void"
    TIMED_OUT = "timed-out"
    RATE_LIMITED = "rate-limited"
    LOGIN_EXPIRED = "login-expired"
    NOT_READY = "not-ready"
    CANCELLED = "cancelled"


# What a model runner may report when a call goes wrong. The rest are decided by the router itself.
FAILURES_FROM_A_RUNNER = frozenset({Outcome.VOID, Outcome.TIMED_OUT, Outcome.RATE_LIMITED, Outcome.LOGIN_EXPIRED})
