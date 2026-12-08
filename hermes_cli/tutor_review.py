"""Spaced review of propositions: when each one is next due to be recalled.

The schedule is SM-2 (Wozniak, 1990), the plain published algorithm: an ease factor per item, the
interval multiplied by it after each successful recall, a failed recall starting the item over.
Ratings are the learner's own (again / hard / good / easy), so a schedule is evidence of
self-reported recall and nothing more.
"""

from __future__ import annotations

from datetime import date, timedelta

RATINGS = {"again": 1, "hard": 3, "good": 4, "easy": 5}
"""The four ratings as SM-2 quality grades (0-5; below 3 is a failed recall)."""

_MIN_EASE = 1.3
_START_EASE = 2.5


def new_item(today: date) -> dict:
    """A proposition entering review: due at once."""
    return {"ease": _START_EASE, "interval_days": 0, "reps": 0, "lapses": 0,
            "due": today.isoformat(), "last_review": None}


def rate(item: dict, rating: str, today: date) -> dict:
    """The item's schedule after one review rated ``rating`` on ``today``."""
    quality = RATINGS[rating]
    if quality < 3:
        # SM-2 restarts a failed item without touching its ease.
        ease, reps, interval, lapses = item["ease"], 0, 1, item["lapses"] + 1
    else:
        ease = max(_MIN_EASE, item["ease"] + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
        reps, lapses = item["reps"] + 1, item["lapses"]
        interval = 1 if reps == 1 else 6 if reps == 2 else max(1, round(item["interval_days"] * ease))
    return {"ease": round(ease, 4), "interval_days": interval, "reps": reps, "lapses": lapses,
            "due": (today + timedelta(days=interval)).isoformat(), "last_review": today.isoformat()}


def due_ids(items: dict[str, dict], today: date) -> list[str]:
    """Items due on or before ``today``, most overdue first."""
    due = [(item["due"], item_id) for item_id, item in items.items() if item["due"] <= today.isoformat()]
    return [item_id for _, item_id in sorted(due)]
