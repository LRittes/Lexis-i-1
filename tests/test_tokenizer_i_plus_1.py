"""Tests for tokenization, contractions, lemmatization, and strict i+1 analysis."""

import pytest

from tutor.tokenizer import analyze_sentence, lemmatize, tokenize_text


class TestTokenizeText:
    def test_preserves_punctuation_and_spaces_for_roundtrip(self):
        text = "She works, doesn't she? Yes, at 8 o'clock!"
        tokens = tokenize_text(text)
        reconstructed = "".join(t.text for t in tokens)
        assert reconstructed == text

    def test_distinguishes_word_tokens_from_punctuation_and_numbers(self):
        tokens = tokenize_text("Today is 2026.")
        words = [t for t in tokens if t.is_word]
        assert [w.text for w in words] == ["Today", "is"]


class TestLemmatization:
    @pytest.mark.parametrize(
        "surface,expected",
        [
            ("works", "work"),
            ("studies", "study"),
            ("watches", "watch"),
            ("boxes", "box"),
            ("cars", "car"),
            ("played", "play"),
            ("studied", "study"),
            ("stopped", "stop"),
            ("running", "run"),
            ("making", "make"),
            ("writing", "write"),
            ("swimming", "swim"),
        ],
    )
    def test_regular_inflections(self, surface, expected):
        assert lemmatize(surface) == expected

    @pytest.mark.parametrize(
        "surface,expected",
        [
            ("am", "be"),
            ("is", "be"),
            ("are", "be"),
            ("was", "be"),
            ("were", "be"),
            ("been", "be"),
            ("has", "have"),
            ("had", "have"),
            ("does", "do"),
            ("did", "do"),
            ("done", "do"),
            ("went", "go"),
            ("gone", "go"),
            ("wrote", "write"),
            ("written", "write"),
            ("took", "take"),
            ("taken", "take"),
            ("made", "make"),
            ("said", "say"),
            ("saw", "see"),
            ("seen", "see"),
            ("gave", "give"),
            ("given", "give"),
            ("spoke", "speak"),
            ("spoken", "speak"),
            ("knew", "know"),
            ("known", "know"),
            ("found", "find"),
            ("thought", "think"),
            ("told", "tell"),
            ("became", "become"),
            ("left", "leave"),
            ("felt", "feel"),
            ("brought", "bring"),
            ("began", "begin"),
            ("begun", "begin"),
            ("kept", "keep"),
            ("held", "hold"),
            ("stood", "stand"),
            ("heard", "hear"),
            ("meant", "mean"),
            ("met", "meet"),
            ("paid", "pay"),
            ("sat", "sit"),
            ("led", "lead"),
            ("read", "read"),
            ("grew", "grow"),
            ("grown", "grow"),
            ("sent", "send"),
            ("built", "build"),
            ("spent", "spend"),
            ("understood", "understand"),
            ("drew", "draw"),
            ("drawn", "draw"),
            ("broke", "break"),
            ("broken", "break"),
            ("chose", "choose"),
            ("chosen", "choose"),
            ("drove", "drive"),
            ("driven", "drive"),
            ("ate", "eat"),
            ("eaten", "eat"),
            ("fell", "fall"),
            ("fallen", "fall"),
            ("forgot", "forget"),
            ("forgotten", "forget"),
            ("children", "child"),
            ("people", "person"),
            ("men", "man"),
            ("women", "woman"),
            ("better", "good"),
            ("best", "good"),
            ("worse", "bad"),
            ("worst", "bad"),
        ],
    )
    def test_irregular_forms(self, surface, expected):
        assert lemmatize(surface) == expected


class TestContractionsAndProperNouns:
    @pytest.mark.parametrize(
        "sentence,known",
        [
            ("Don't worry.", {"do", "not", "worry"}),
            ("She doesn't work.", {"she", "do", "not", "work"}),
            ("It isn't ready.", {"it", "be", "not", "ready"}),
            ("They aren't here.", {"they", "be", "not", "here"}),
            ("She's a student.", {"she", "be", "a", "student"}),
            ("He's busy.", {"he", "be", "busy"}),
            ("It's cold.", {"it", "be", "cold"}),
            ("I'm tired.", {"i", "be", "tired"}),
            ("You're right.", {"you", "be", "right"}),
            ("We're late.", {"we", "be", "late"}),
            ("They're fine.", {"they", "be", "fine"}),
            ("She didn't go.", {"she", "do", "not", "go"}),
            ("We haven't seen it.", {"we", "have", "not", "see", "it"}),
            ("He hasn't arrived.", {"he", "have", "not", "arrive"}),
            ("They won't stay.", {"they", "will", "not", "stay"}),
            ("I can't help.", {"i", "can", "not", "help"}),
            ("She wouldn't wait.", {"she", "will", "not", "wait"}),
            ("He couldn't sleep.", {"he", "can", "not", "sleep"}),
            ("You shouldn't stop.", {"you", "should", "not", "stop"}),
        ],
    )
    def test_contractions_resolve_to_known_lemmas(self, sentence, known):
        analysis = analyze_sentence(sentence, known)
        assert analysis.unknown_count == 0
        assert analysis.status == "review"
        assert analysis.is_valid_input is True

    def test_proper_nouns_days_months_and_numbers_are_excluded(self):
        known = {"live", "in", "on", "prepare", "for", "the", "exam"}
        sentence = "Maria and Lucas live in London on Monday in January 2026 for the TOEFL exam."
        known_full = known | {"and"}
        analysis = analyze_sentence(sentence, known_full)
        assert analysis.unknown_lemmas == []
        assert analysis.status == "review"

    def test_capitalized_unknown_non_proper_word_at_start_is_still_counted(self):
        known = {"the", "student", "read", "it"}
        analysis = analyze_sentence("Fascinating, the student read it.", known)
        assert analysis.unknown_lemmas == ["fascinating"]
        assert analysis.status == "i_plus_1"


class TestAnalyzeSentenceIPlus1:
    def test_review_when_all_words_known(self):
        known = {"she", "work", "every", "day"}
        analysis = analyze_sentence("She works every day.", known)
        assert analysis.status == "review"
        assert analysis.is_i_plus_1 is False
        assert analysis.is_valid_input is True
        assert analysis.unknown_count == 0
        assert analysis.new_word is None

    def test_i_plus_1_when_exactly_one_unknown_lemma(self):
        known = {"she", "read", "a", "book"}
        analysis = analyze_sentence("She reads a fascinating book.", known)
        assert analysis.status == "i_plus_1"
        assert analysis.is_i_plus_1 is True
        assert analysis.is_valid_input is True
        assert analysis.unknown_count == 1
        assert analysis.new_word == "fascinating"
        assert analysis.unknown_lemmas == ["fascinating"]

    def test_repeated_unknown_lemma_counts_as_one(self):
        known = {"she", "like", "the", "method", "and", "he", "also", "want", "data"}
        analysis = analyze_sentence("She likes the reliable method, and he also wants reliable data.", known)
        assert analysis.unknown_count == 1
        assert analysis.new_word == "reliable"
        assert analysis.status == "i_plus_1"
        assert analysis.is_i_plus_1 is True

    def test_too_hard_when_two_or_more_unknown_lemmas(self):
        known = {"she", "read", "a", "book"}
        analysis = analyze_sentence("She carefully analyzed a comprehensive thesis.", known)
        assert analysis.status == "too_hard"
        assert analysis.is_i_plus_1 is False
        assert analysis.is_valid_input is False
        assert analysis.unknown_count >= 2

    def test_toggling_word_status_immediately_reclassifies_sentence(self):
        sentence = "He studies daily."
        known_all = {"he", "study", "daily"}
        assert analyze_sentence(sentence, known_all).status == "review"

        known_minus_one = {"he", "study"}
        res = analyze_sentence(sentence, known_minus_one)
        assert res.status == "i_plus_1"
        assert res.new_word == "daily"

        known_back = known_minus_one | {"daily"}
        assert analyze_sentence(sentence, known_back).status == "review"
