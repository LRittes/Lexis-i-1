"""Prerequisite DAG, cumulative recycling, mastery gate (80% unassisted), and adaptive remediation."""

from typing import Dict, List, Optional, Set, Tuple

from tutor.models import Exercise, SessionSummary, Topic
from tutor.tokenizer import analyze_sentence

MASTERY_THRESHOLD = 0.8


def compute_topic_statuses(
    topics: List[Topic],
    mastered_ids: Set[str],
    in_progress_ids: Set[str],
) -> Dict[str, str]:
    """Compute locked/unlocked/in_progress/mastered status for each topic."""
    statuses: Dict[str, str] = {}
    for topic in topics:
        if topic.id in mastered_ids:
            statuses[topic.id] = "mastered"
        elif all(req in mastered_ids for req in topic.prerequisites):
            statuses[topic.id] = "in_progress" if topic.id in in_progress_ids else "unlocked"
        else:
            statuses[topic.id] = "locked"
    return statuses


def _mastered_grammar_tags(all_topics: List[Topic], mastered_ids: Set[str]) -> Set[str]:
    tags: Set[str] = set()
    for t in all_topics:
        if t.id in mastered_ids:
            tags.update(t.grammar_tags)
    return tags


def select_lesson_exercises(
    topic: Topic,
    all_topics: List[Topic],
    mastered_ids: Set[str],
    known_words: Set[str],
    limit: int = 5,
) -> Tuple[List[Exercise], List[str]]:
    """Select strict i+1 exercises prioritizing cumulative recycling of mastered grammar tags."""
    prior_tags = _mastered_grammar_tags(all_topics, mastered_ids)
    candidates: List[Tuple[int, int, Exercise]] = []
    recycled: Set[str] = set()

    for idx, ex in enumerate(topic.exercises):
        if ex.remedial:
            continue

        # Check strict i+1 on the exercise sentence (skip blanks marked with ___)
        if ex.type in {"fill_blank", "complete_word"}:
            check_text = ex.sentence.replace("___", " ").replace("____", " ").replace("_____", " ")
            # Mask partial prefix+blank words like nec____
            cleaned_tokens = [tok for tok in check_text.split() if "_" not in tok]
            check_text = " ".join(cleaned_tokens)
        else:
            check_text = ex.sentence

        if check_text.strip() and ex.type != "free_write":
            analysis = analyze_sentence(check_text, known_words)
            if not analysis.is_valid_input:
                continue

        overlap = prior_tags.intersection(ex.grammar_tags)
        recycled.update(overlap)
        candidates.append((len(overlap), -idx, ex))

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected = [item[2] for item in candidates[:limit]]
    return selected, sorted(recycled)


def evaluate_session_mastery(attempts: List[Dict]) -> SessionSummary:
    """Validate mastery strictly: >= 80% correct WITHOUT hints."""
    total = len(attempts)
    raw_correct = sum(1 for a in attempts if a.get("is_correct"))
    hints_used = sum(1 for a in attempts if a.get("used_hint"))
    unassisted_correct = sum(
        1 for a in attempts if a.get("is_correct") and not a.get("used_hint")
    )
    score = (unassisted_correct / total) if total > 0 else 0.0
    mastered = total > 0 and score >= MASTERY_THRESHOLD

    review_items: List[str] = []
    seen = set()
    for a in attempts:
        if not a.get("is_correct") or a.get("used_hint"):
            key = a.get("exercise_id") or a.get("prompt") or "item"
            if key not in seen:
                seen.add(key)
                review_items.append(key)

    return SessionSummary(
        total=total,
        raw_correct=raw_correct,
        unassisted_correct=unassisted_correct,
        hints_used=hints_used,
        score=score,
        mastered=mastered,
        review_items=review_items,
    )


def get_remedial_exercise(
    topic: Topic,
    recent_attempts: List[Dict],
    used_ids: Set[str],
) -> Optional[Exercise]:
    """Return a simplified remedial exercise after 2 consecutive errors."""
    if len(recent_attempts) < 2:
        return None
    last_two = recent_attempts[-2:]
    if any(a.get("is_correct") for a in last_two):
        return None

    weak_tags: Set[str] = set()
    for a in last_two:
        weak_tags.update(a.get("grammar_tags", []))

    remedials = [
        ex for ex in topic.exercises if (ex.remedial or ex.difficulty == 0) and ex.id not in used_ids
    ]
    if not remedials:
        return None

    remedials.sort(key=lambda ex: len(weak_tags.intersection(ex.grammar_tags)), reverse=True)
    return remedials[0]


def get_language_mode(mastered_count: int, total_count: int) -> str:
    """Shift instructional language from PT explanations toward bilingual/EN primary at B1."""
    if total_count <= 0:
        return "pt_explanations"
    ratio = mastered_count / total_count
    if ratio >= 0.65:
        return "bilingual_en_primary"
    return "pt_explanations"
