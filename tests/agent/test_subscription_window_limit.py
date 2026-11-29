"""A subscription CLI's spent plan window: a rate limit until the reset it names, never a blind retry.

Live (27.11), claude-cli answered "You've hit your 5-hour limit · resets 10:20am (UTC)"; Hermes read it as
an unknown error, retried the spent window three times on every turn and told the user "provider failure".
"""

from __future__ import annotations

import time
from datetime import datetime, UTC

import pytest

from agent.cli_subscription_process import CLIReportedError
from agent.error_classifier import FailoverReason, classify_api_error
from agent.retry_utils import _RESETS_AT_CLOCK_RE, _resets_at_clock_seconds

LIVE = ("claude CLI reported an error: You've hit your 5-hour limit · resets 10:20am (UTC); "
        "no HTTP fallback was attempted.")


@pytest.mark.parametrize("message", [
    LIVE,
    "claude CLI reported an error: You’ve hit your weekly limit · resets Dec 3, 5pm (Europe/Moscow)",
])
def test_a_spent_window_falls_back_instead_of_retrying(message):
    verdict = classify_api_error(CLIReportedError(message), provider="claude-cli", model="default")
    assert verdict.reason is FailoverReason.rate_limit
    assert verdict.should_fallback


def test_a_window_without_a_named_reset_keeps_the_generic_rules():
    verdict = classify_api_error(CLIReportedError("You've hit your weekly usage limit."), provider="claude-cli")
    assert verdict.reason is FailoverReason.billing


def test_the_named_reset_benches_the_primary_until_then():
    verdict = classify_api_error(CLIReportedError(LIVE), provider="claude-cli", model="default")
    delay = verdict.error_context["reset_at"] - time.time()
    assert 0 < delay <= 24 * 3600


@pytest.mark.parametrize(("text", "now", "hours"), [
    ("resets 10:20am (UTC)", datetime(2026, 11, 27, 9, 45, tzinfo=UTC), 35 / 60),
    ("resets 10:20am (UTC)", datetime(2026, 11, 27, 11, 0, tzinfo=UTC), 23 + 20 / 60),  # tomorrow's
    ("resets 5pm (europe/moscow)", datetime(2026, 11, 27, 13, 0, tzinfo=UTC), 1),  # lower-cased zone
    ("resets dec 3, 5pm (europe/moscow)", datetime(2026, 11, 29, 14, 0, tzinfo=UTC), 4 * 24),
    ("resets jan 2, 12am (utc)", datetime(2026, 12, 31, 0, 0, tzinfo=UTC), 48),
])
def test_a_wall_clock_reset_is_its_next_occurrence(text, now, hours):
    seconds = _resets_at_clock_seconds(_RESETS_AT_CLOCK_RE.search(text), now)
    assert seconds == pytest.approx(hours * 3600)


def test_an_unknown_zone_names_no_reset():
    assert _resets_at_clock_seconds(_RESETS_AT_CLOCK_RE.search("resets 5pm (Mars/Olympus)")) is None
