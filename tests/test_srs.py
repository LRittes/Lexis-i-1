"""Tests for the adapted SM-2 spaced repetition scheduler."""

from datetime import datetime, timedelta, timezone

from tutor.models import SRSCard
from tutor.srs import get_due_cards, schedule_review


BASE_TIME = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


class TestSRSScheduling:
    def test_progression_intervals_on_consecutive_correct_answers(self):
        card = SRSCard(
            item_key="vocab:reliable",
            item_type="vocab",
            prompt="reliable",
            answer="confiável",
            interval_days=0,
            ease_factor=2.5,
            repetitions=0,
            lapses=0,
            due_at=BASE_TIME.isoformat(),
        )
        expected_intervals = [1, 3, 7, 14, 30]
        now = BASE_TIME
        for expected in expected_intervals:
            card = schedule_review(card, is_correct=True, now=now)
            assert card.interval_days == expected
            due = datetime.fromisoformat(card.due_at)
            assert due == now + timedelta(days=expected)
            now = due

    def test_incorrect_answer_resets_interval_increments_lapses_and_lowers_ease(self):
        card = SRSCard(
            item_key="topic:g02",
            item_type="topic",
            prompt="Present Simple 3rd person",
            answer="he/she/it + -s",
            interval_days=14,
            ease_factor=2.5,
            repetitions=4,
            lapses=0,
            due_at=BASE_TIME.isoformat(),
        )
        updated = schedule_review(card, is_correct=False, now=BASE_TIME)
        assert updated.interval_days == 1
        assert updated.repetitions == 0
        assert updated.lapses == 1
        assert updated.ease_factor < 2.5
        assert updated.ease_factor >= 1.3
        assert datetime.fromisoformat(updated.due_at) == BASE_TIME + timedelta(days=1)

    def test_ease_factor_respects_minimum_floor(self):
        card = SRSCard(
            item_key="vocab:rare",
            item_type="vocab",
            prompt="rare",
            answer="raro",
            interval_days=3,
            ease_factor=1.35,
            repetitions=2,
            lapses=3,
            due_at=BASE_TIME.isoformat(),
        )
        updated = schedule_review(card, is_correct=False, now=BASE_TIME)
        assert updated.ease_factor == 1.3

    def test_easy_difficulty_schedules_shorter_interval_and_smaller_ease_gain(self):
        base_card = SRSCard(
            item_key="vocab:schedule",
            item_type="vocab",
            prompt="schedule",
            answer="agenda",
            interval_days=7,
            ease_factor=2.5,
            repetitions=3,
            lapses=0,
            due_at=BASE_TIME.isoformat(),
        )
        hard_next = schedule_review(base_card, is_correct=True, now=BASE_TIME, difficulty="hard")
        easy_next = schedule_review(base_card, is_correct=True, now=BASE_TIME, difficulty="easy")
        assert hard_next.interval_days == 14
        assert easy_next.interval_days < hard_next.interval_days
        assert easy_next.interval_days == 7
        assert easy_next.ease_factor < hard_next.ease_factor
        assert easy_next.ease_factor == 2.52

    def test_used_hint_reduces_srs_interval_and_ease_and_stacks_with_easy(self):
        base_card = SRSCard(
            item_key="vocab:delay",
            item_type="vocab",
            prompt="delay",
            answer="atrasar",
            interval_days=7,
            ease_factor=2.5,
            repetitions=3,
            lapses=0,
            due_at=BASE_TIME.isoformat(),
        )
        hard_no_hint = schedule_review(base_card, is_correct=True, now=BASE_TIME, difficulty="hard", used_hint=False)
        hard_hint = schedule_review(base_card, is_correct=True, now=BASE_TIME, difficulty="hard", used_hint=True)
        easy_hint = schedule_review(base_card, is_correct=True, now=BASE_TIME, difficulty="easy", used_hint=True)

        assert hard_no_hint.interval_days == 14
        assert hard_hint.interval_days == 7
        assert hard_hint.ease_factor == 2.52
        assert easy_hint.interval_days == 4
        assert easy_hint.ease_factor == 2.5


class TestGetDueCards:
    def test_returns_only_due_cards_sorted_oldest_first(self):
        cards = [
            SRSCard("c1", "vocab", "a", "a", 1, 2.5, 1, 0, (BASE_TIME + timedelta(days=1)).isoformat()),
            SRSCard("c2", "vocab", "b", "b", 1, 2.5, 1, 0, (BASE_TIME - timedelta(hours=5)).isoformat()),
            SRSCard("c3", "vocab", "c", "c", 1, 2.5, 1, 0, (BASE_TIME - timedelta(days=2)).isoformat()),
            SRSCard("c4", "vocab", "d", "d", 1, 2.5, 1, 0, BASE_TIME.isoformat()),
        ]
        due = get_due_cards(cards, now=BASE_TIME)
        assert [c.item_key for c in due] == ["c3", "c2", "c4"]
