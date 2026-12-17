"""Sync retry policy (spec §5.3 / §7.1). Pure: which failures retry, after how long, and when a
job is dead. Throttling waits without using an attempt; auth, scope, validation and limit errors
never retry (the connector needs a person)."""

import random

# 30 s -> 1 m -> 5 m -> 15 m -> 1 h -> 4 h -> 12 h -> 24 h, then dead
BACKOFF_SECONDS = (30, 60, 300, 900, 3600, 14400, 43200, 86400)
MAX_ATTEMPTS = len(BACKOFF_SECONDS)
RETRYABLE = {"SHOPIFY_UNAVAILABLE", "SHOPIFY_SYNC_FAILED", "SYNC_INTERRUPTED"}
FREE_RETRY = {"SHOPIFY_THROTTLED"}  # quota: wait, but do not consume an attempt


def plan(error: str, attempt: int, jitter: float | None = None) -> tuple[str, int, int]:
    """-> (outcome, attempts used after this failure, delay seconds).
    outcome: "retry" | "dead" | "failed" (non-retryable)."""
    if error not in RETRYABLE | FREE_RETRY:
        return "failed", attempt, 0
    used = attempt if error in FREE_RETRY else attempt + 1
    if used >= MAX_ATTEMPTS:
        return "dead", used, 0
    step = BACKOFF_SECONDS[used - 1 if error in RETRYABLE else used]
    factor = random.uniform(0.8, 1.2) if jitter is None else jitter  # noqa: S311 - not security
    return "retry", used, max(1, round(step * factor))
