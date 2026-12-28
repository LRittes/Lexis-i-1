"""Tests for the 5-item diagnostic test and CEFR/vocabulary initialization."""

from tutor.diagnostic import (
    evaluate_diagnostic,
    get_diagnostic_questions_public,
    initial_known_vocabulary,
)


class TestDiagnosticQuestions:
    def test_has_five_questions_covering_required_skills_without_leaking_answers(self):
        questions = get_diagnostic_questions_public()
        assert len(questions) == 5
        skills = {q["skill"] for q in questions}
        assert "grammar_3rd_person" in skills
        assert "word_order" in skills
        assert "past_vs_perfect" in skills
        assert "vocabulary" in skills
        assert "spelling" in skills
        for q in questions:
            assert "answer" not in q
            assert "expected" not in q
            assert "accepted_answers" not in q


class TestDiagnosticCalibration:
    def test_low_score_starts_at_a2_with_no_topics_skipped(self):
        result = evaluate_diagnostic(
            {
                "d1": "work",
                "d2": "She always go to work",
                "d3": "live",
                "d4": "wrongword",
                "d5": "necesary",
            }
        )
        assert result.score == 0
        assert result.cefr_level == "A2"
        assert result.mastered_topics == []
        assert result.start_topic_id == "g01_pronouns_be"
        assert all(not item["is_correct"] and item["explanation_pt"] for item in result.feedback)

    def test_mid_score_with_q1_correct_marks_g01_and_sets_a2_plus(self):
        result = evaluate_diagnostic(
            {
                "d1": "works",
                "d2": "She always goes to work.",
                "d3": "have lived",
                "d4": "wrong",
                "d5": "necesary",
            }
        )
        assert result.score == 3
        assert result.cefr_level == "A2+"
        assert result.mastered_topics == ["g01_pronouns_be"]
        assert result.start_topic_id == "g02_present_simple_3rd"

    def test_perfect_score_sets_b1_minus_and_masters_first_two_topics(self):
        result = evaluate_diagnostic(
            {
                "d1": "works",
                "d2": "She always goes to work.",
                "d3": "have lived",
                "d4": "reliable",
                "d5": "necessary",
            }
        )
        assert result.score == 5
        assert result.cefr_level == "B1-"
        assert result.mastered_topics == ["g01_pronouns_be", "g02_present_simple_3rd"]
        assert result.start_topic_id == "g03_negatives_questions"

    def test_initial_vocabulary_excludes_future_topic_targets(self):
        base = {"she", "work", "daily", "reliable", "necessary"}
        future_targets = {"reliable", "necessary"}
        known = initial_known_vocabulary(base_lemmas=base, mastered_topic_targets=set(), all_topic_targets=future_targets)
        assert "she" in known
        assert "work" in known
        assert "reliable" not in known
        assert "necessary" not in known

        known_after = initial_known_vocabulary(
            base_lemmas=base,
            mastered_topic_targets={"reliable"},
            all_topic_targets=future_targets,
        )
        assert "reliable" in known_after
        assert "necessary" not in known_after
