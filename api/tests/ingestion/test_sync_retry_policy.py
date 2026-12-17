"""Sync retry policy (spec §5.3 / §7.1, RB-02): backoff 30 s -> 24 h over 8 attempts, then dead;
throttling waits without using an attempt; auth / scope / limit errors never retry."""

import pytest
from app.ingestion.domain.sync_retry import BACKOFF_SECONDS, MAX_ATTEMPTS, plan

pytestmark = pytest.mark.req("REQ-123")


def test_backoff_follows_the_spec_then_dies():
    delays, attempt = [], 0
    while True:
        outcome, attempt, delay = plan("SHOPIFY_UNAVAILABLE", attempt, jitter=1.0)
        if outcome != "retry":
            break
        delays.append(delay)
    assert delays == [30, 60, 300, 900, 3600, 14400, 43200]
    assert (outcome, attempt) == ("dead", MAX_ATTEMPTS) and MAX_ATTEMPTS == 8
    assert BACKOFF_SECONDS[-1] == 86400


def test_jitter_stays_within_twenty_percent():
    for _ in range(200):
        _, _, delay = plan("SYNC_INTERRUPTED", 3)
        assert 720 <= delay <= 1080  # 15 min +- 20 %


def test_throttling_does_not_use_an_attempt():
    assert plan("SHOPIFY_THROTTLED", 2, jitter=1.0) == ("retry", 2, 300)


@pytest.mark.parametrize(
    "error",
    ["CONNECTOR_REVOKED", "SHOPIFY_SCOPE_MISSING", "SHOPIFY_SYNC_LIMIT", "CONNECTOR_PAUSED"],
)
def test_errors_a_person_must_fix_never_retry(error):
    assert plan(error, 0) == ("failed", 0, 0)
