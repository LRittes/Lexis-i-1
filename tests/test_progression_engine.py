"""Tests for prerequisite DAG, cumulative recycling, mastery gate, and adaptive simplification."""

from tutor.models import Exercise, Topic, VocabItem
from tutor.progression import (
    compute_topic_statuses,
    evaluate_session_mastery,
    get_language_mode,
    get_remedial_exercise,
    select_lesson_exercises,
)


def _make_sample_topics():
    return [
        Topic(
            id="g01_pronouns_be",
            title="Pronomes e verbo to be",
            module="Gramática estrutural",
            order=1,
            prerequisites=[],
            grammar_tags=["pronouns", "to_be"],
            toefl_link="Build a Sentence",
            explanation_pt="Explicacao curta.",
            explanation_en="Short explanation.",
            examples=["She is a student."],
            new_vocab=[VocabItem("student", "estudante", "noun")],
            exercises=[],
        ),
        Topic(
            id="g02_present_simple_3rd",
            title="Present Simple (he/she/it)",
            module="Gramática estrutural",
            order=2,
            prerequisites=["g01_pronouns_be"],
            grammar_tags=["he_she_it", "present_simple_s"],
            toefl_link="Build a Sentence",
            explanation_pt="Adicione -s.",
            explanation_en="Add -s.",
            examples=["He works every day."],
            new_vocab=[VocabItem("work", "trabalhar", "verb")],
            exercises=[],
        ),
        Topic(
            id="g03_negatives_questions",
            title="Negativas e perguntas",
            module="Gramática estrutural",
            order=3,
            prerequisites=["g02_present_simple_3rd"],
            grammar_tags=["do_does", "questions"],
            toefl_link="Build a Sentence",
            explanation_pt="Use does com he/she/it.",
            explanation_en="Use does with he/she/it.",
            examples=["Does she work here?"],
            new_vocab=[VocabItem("schedule", "agenda", "noun")],
            exercises=[
                Exercise(
                    id="ex_plain",
                    type="fill_blank",
                    prompt_pt="Complete:",
                    prompt_en="Complete:",
                    sentence="They ___ not live here.",
                    expected_answer="do",
                    explanation_pt="Use do para they.",
                    grammar_tags=["do_does"],
                ),
                Exercise(
                    id="ex_recycle_he",
                    type="fill_blank",
                    prompt_pt="Complete:",
                    prompt_en="Complete:",
                    sentence="He ___ not work here.",
                    expected_answer="does",
                    explanation_pt="Use does para he.",
                    grammar_tags=["do_does", "he_she_it"],
                ),
                Exercise(
                    id="ex_recycle_she",
                    type="fill_blank",
                    prompt_pt="Complete:",
                    prompt_en="Complete:",
                    sentence="She ___ not read the schedule.",
                    expected_answer="does",
                    explanation_pt="Use does para she.",
                    grammar_tags=["do_does", "he_she_it"],
                ),
                Exercise(
                    id="ex_too_hard",
                    type="fill_blank",
                    prompt_pt="Complete:",
                    prompt_en="Complete:",
                    sentence="She ___ incomprehensible bureaucratic protocols.",
                    expected_answer="does",
                    explanation_pt="Muito dificil.",
                    grammar_tags=["do_does", "he_she_it"],
                ),
                Exercise(
                    id="ex_remedial",
                    type="fill_blank",
                    prompt_pt="Versao simples:",
                    prompt_en="Simple version:",
                    sentence="He ___ not work.",
                    expected_answer="does",
                    explanation_pt="Use does com he.",
                    grammar_tags=["do_does", "he_she_it"],
                    difficulty=0,
                    remedial=True,
                ),
            ],
        ),
    ]


class TestPrerequisiteDAG:
    def test_only_root_unlocked_initially(self):
        topics = _make_sample_topics()
        statuses = compute_topic_statuses(topics, mastered_ids=set(), in_progress_ids=set())
        assert statuses["g01_pronouns_be"] == "unlocked"
        assert statuses["g02_present_simple_3rd"] == "locked"
        assert statuses["g03_negatives_questions"] == "locked"

    def test_mastering_prerequisite_unlocks_next(self):
        topics = _make_sample_topics()
        statuses = compute_topic_statuses(
            topics,
            mastered_ids={"g01_pronouns_be"},
            in_progress_ids={"g02_present_simple_3rd"},
        )
        assert statuses["g01_pronouns_be"] == "mastered"
        assert statuses["g02_present_simple_3rd"] == "in_progress"
        assert statuses["g03_negatives_questions"] == "locked"


class TestCumulativeRecyclingAndStrictFilter:
    def test_prioritizes_exercises_recycling_mastered_tags_and_filters_too_hard(self):
        topics = _make_sample_topics()
        topic = topics[2]
        known = {"they", "do", "not", "live", "here", "he", "work", "she", "read", "the"}
        selected, recycled = select_lesson_exercises(
            topic=topic,
            all_topics=topics,
            mastered_ids={"g01_pronouns_be", "g02_present_simple_3rd"},
            known_words=known,
            limit=3,
        )
        ids = [ex.id for ex in selected]
        assert "ex_too_hard" not in ids
        assert "ex_remedial" not in ids
        assert ids[:2] == ["ex_recycle_he", "ex_recycle_she"]
        assert "he_she_it" in recycled


class TestMasteryGate80PercentWithoutHints:
    def test_four_of_five_without_hints_is_mastered(self):
        attempts = [
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": False, "used_hint": False},
        ]
        summary = evaluate_session_mastery(attempts)
        assert summary.score == 0.8
        assert summary.unassisted_correct == 4
        assert summary.total == 5
        assert summary.mastered is True

    def test_three_of_five_is_not_mastered(self):
        attempts = [
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": False, "used_hint": False},
            {"is_correct": False, "used_hint": False},
        ]
        summary = evaluate_session_mastery(attempts)
        assert summary.score == 0.6
        assert summary.mastered is False

    def test_hint_disqualifies_credit_for_mastery(self):
        attempts = [
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": False},
            {"is_correct": True, "used_hint": True},
            {"is_correct": False, "used_hint": False},
        ]
        summary = evaluate_session_mastery(attempts)
        assert summary.raw_correct == 4
        assert summary.unassisted_correct == 3
        assert summary.score == 0.6
        assert summary.mastered is False


class TestAdaptiveSimplificationAndLanguageRatio:
    def test_remedial_selected_after_two_consecutive_errors(self):
        topic = _make_sample_topics()[2]
        remedial = get_remedial_exercise(
            topic=topic,
            recent_attempts=[
                {"is_correct": False, "grammar_tags": ["do_does", "he_she_it"]},
                {"is_correct": False, "grammar_tags": ["do_does", "he_she_it"]},
            ],
            used_ids={"ex_recycle_he", "ex_recycle_she"},
        )
        assert remedial is not None
        assert remedial.id == "ex_remedial"

    def test_no_remedial_after_only_one_error(self):
        topic = _make_sample_topics()[2]
        remedial = get_remedial_exercise(
            topic=topic,
            recent_attempts=[
                {"is_correct": True, "grammar_tags": ["do_does"]},
                {"is_correct": False, "grammar_tags": ["do_does"]},
            ],
            used_ids=set(),
        )
        assert remedial is None

    def test_language_mode_shifts_from_pt_to_bilingual_at_b1(self):
        assert get_language_mode(mastered_count=2, total_count=15) == "pt_explanations"
        assert get_language_mode(mastered_count=10, total_count=15) == "bilingual_en_primary"
