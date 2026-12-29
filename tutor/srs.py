"""Adapted SM-2 spaced repetition scheduler."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from tutor.models import SRSCard

BASE_INTERVALS = [1, 3, 7, 14, 30]
MIN_EASE_FACTOR = 1.3


def _ensure_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def schedule_review(
    card: SRSCard,
    is_correct: bool,
    now: Optional[datetime] = None,
    difficulty: str = "hard",
    used_hint: bool = False,
) -> SRSCard:
    """Update an SRS card interval, ease factor, repetitions, lapses, and due date."""
    current = _ensure_utc(now)
    is_easy = str(difficulty or "hard").strip().lower() == "easy"

    if is_correct:
        reps = card.repetitions + 1
        if reps <= len(BASE_INTERVALS):
            interval = BASE_INTERVALS[reps - 1]
        else:
            interval = max(BASE_INTERVALS[-1], round(card.interval_days * card.ease_factor))
        multiplier = 1.0
        ease_delta = 0.05
        if is_easy:
            multiplier *= 0.5
            ease_delta -= 0.03
        if used_hint:
            multiplier *= 0.5
            ease_delta -= 0.03
        if multiplier < 1.0:
            interval = max(1, round(interval * multiplier))
        ease = min(3.0, round(card.ease_factor + max(0.0, ease_delta), 2))
        lapses = card.lapses
    else:
        reps = 0
        interval = 1
        ease = max(MIN_EASE_FACTOR, round(card.ease_factor - 0.2, 2))
        lapses = card.lapses + 1

    due = current + timedelta(days=interval)
    return SRSCard(
        item_key=card.item_key,
        item_type=card.item_type,
        prompt=card.prompt,
        answer=card.answer,
        interval_days=interval,
        ease_factor=ease,
        repetitions=reps,
        lapses=lapses,
        due_at=due.isoformat(),
        last_reviewed_at=current.isoformat(),
        context_sentence=card.context_sentence,
    )


def get_due_cards(cards: List[SRSCard], now: Optional[datetime] = None) -> List[SRSCard]:
    """Return all cards due at or before `now`, ordered oldest due first."""
    current = _ensure_utc(now)
    due_cards: List[SRSCard] = []
    for card in cards:
        due_dt = datetime.fromisoformat(card.due_at)
        if due_dt.tzinfo is None:
            due_dt = due_dt.replace(tzinfo=timezone.utc)
        if due_dt <= current:
            due_cards.append(card)
    due_cards.sort(key=lambda c: c.due_at)
    return due_cards
