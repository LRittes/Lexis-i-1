"""Tests for the 10-question AI practice feature with strict i+1 validation and SRS error tracking."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tutor.ai_client import AIClient
from tutor.curriculum_data import PHASE_1_TOPICS
from tutor.web import create_app


def _make_valid_questions():
    """Return 10 structurally valid i+1 questions covering all 5 types."""
    return [
        {
            "id": "q1",
            "type": "fill_blank",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Complete com a forma correta do verbo (work):",
            "sentence": "She ___ at home every day.",
            "full_sentence": "She works at home every day.",
            "expected_answer": "works",
            "grammar_tags": ["he_she_it", "present_simple_s"],
            "explanation_pt": "Com 'she', adicione -s ao verbo no Present Simple.",
        },
        {
            "id": "q2",
            "type": "translate_pt_en",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Traduza para o ingles:",
            "sentence_pt": "Ele estuda todos os dias.",
            "full_sentence": "He studies every day.",
            "expected_answer": "He studies every day.",
            "grammar_tags": ["he_she_it", "present_simple_s"],
            "explanation_pt": "Com 'he', 'study' vira 'studies'.",
        },
        {
            "id": "q3",
            "type": "error_correction",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Corrija a frase:",
            "sentence": "She work at the library.",
            "full_sentence": "She works at the library.",
            "expected_answer": "She works at the library.",
            "grammar_tags": ["he_she_it"],
            "explanation_pt": "Terceira pessoa exige -s: 'works'.",
        },
        {
            "id": "q4",
            "type": "sentence_order",
            "topic_id": "g01_pronouns_be",
            "prompt_pt": "Ordene as palavras:",
            "tokens": ["ready.", "is", "She"],
            "full_sentence": "She is ready.",
            "expected_answer": "She is ready.",
            "grammar_tags": ["to_be", "he_she_it"],
            "explanation_pt": "Ordem afirmativa: sujeito + verbo to be + adjetivo.",
        },
        {
            "id": "q5",
            "type": "complete_word",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Complete a palavra (agenda):",
            "sentence": "He checks his sch_____ daily.",
            "prefix": "sch",
            "full_sentence": "He checks his schedule daily.",
            "expected_answer": "schedule",
            "grammar_tags": ["spelling", "he_she_it"],
            "explanation_pt": "Grafia correta: 'schedule'.",
        },
        {
            "id": "q6",
            "type": "fill_blank",
            "topic_id": "g01_pronouns_be",
            "prompt_pt": "Complete com am, is ou are:",
            "sentence": "They ___ ready for class.",
            "full_sentence": "They are ready for class.",
            "expected_answer": "are",
            "grammar_tags": ["to_be"],
            "explanation_pt": "O sujeito 'they' exige 'are'.",
        },
        {
            "id": "q7",
            "type": "translate_pt_en",
            "topic_id": "g01_pronouns_be",
            "prompt_pt": "Traduza para o ingles:",
            "sentence_pt": "Ela e pontual.",
            "full_sentence": "She is punctual.",
            "expected_answer": "She is punctual.",
            "grammar_tags": ["to_be", "he_she_it"],
            "explanation_pt": "Use 'is' com 'she'.",
        },
        {
            "id": "q8",
            "type": "error_correction",
            "topic_id": "g01_pronouns_be",
            "prompt_pt": "Corrija o erro:",
            "sentence": "He are in the room.",
            "full_sentence": "He is in the room.",
            "expected_answer": "He is in the room.",
            "grammar_tags": ["to_be", "he_she_it"],
            "explanation_pt": "Use 'is' com 'he'.",
        },
        {
            "id": "q9",
            "type": "sentence_order",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Ordene a frase:",
            "tokens": ["reads", "She", "books."],
            "full_sentence": "She reads books.",
            "expected_answer": "She reads books.",
            "grammar_tags": ["he_she_it"],
            "explanation_pt": "Sujeito + verbo com -s + objeto.",
        },
        {
            "id": "q10",
            "type": "complete_word",
            "topic_id": "g01_pronouns_be",
            "prompt_pt": "Complete a palavra (pontual):",
            "sentence": "He is pun_____ today.",
            "prefix": "pun",
            "full_sentence": "He is punctual today.",
            "expected_answer": "punctual",
            "grammar_tags": ["spelling", "he_she_it"],
            "explanation_pt": "Grafia correta: 'punctual'.",
        },
    ]


class TestScopeAndValidator:
    def test_build_practice_scope_smart_mix_and_topic_filter(self):
        from tutor.ai_practice import build_practice_scope

        mix = build_practice_scope(
            all_topics=PHASE_1_TOPICS,
            mastered_ids={"g01_pronouns_be"},
            next_topic_id="g02_present_simple_3rd",
            recent_error_tags=["he_she_it", "spelling"],
            selected_topic_id=None,
        )
        assert mix["mode"] == "smart_mix"
        topic_ids = [t.id for t in mix["topics"]]
        assert "g01_pronouns_be" in topic_ids
        assert "g02_present_simple_3rd" in topic_ids
        assert "spelling" in mix["error_tags"]

        single = build_practice_scope(
            all_topics=PHASE_1_TOPICS,
            mastered_ids={"g01_pronouns_be"},
            next_topic_id="g02_present_simple_3rd",
            recent_error_tags=["he_she_it"],
            selected_topic_id="g02_present_simple_3rd",
        )
        assert single["mode"] == "single_topic"
        assert [t.id for t in single["topics"]] == ["g02_present_simple_3rd"]
        assert "to_be" in single["recycled_tags"]

    def test_validate_ai_question_i1_accepts_valid_and_rejects_too_hard_or_malformed(self):
        from tutor.ai_practice import validate_ai_question_i1

        known = {"she", "he", "work", "at", "home", "every", "day", "study", "be", "ready", "library", "the"}

        ok_q = _make_valid_questions()[0]
        is_ok, reason, rejected = validate_ai_question_i1(ok_q, known)
        assert is_ok is True
        assert reason == ""
        assert rejected == []

        too_hard = {
            "id": "bad1",
            "type": "translate_pt_en",
            "prompt_pt": "Traduza:",
            "sentence_pt": "Ela analisou meticulosamente a hipotese.",
            "full_sentence": "She meticulously scrutinized the unprecedented hypothesis.",
            "expected_answer": "She meticulously scrutinized the unprecedented hypothesis.",
        }
        is_ok, reason, rejected = validate_ai_question_i1(too_hard, known)
        assert is_ok is False
        assert reason == "too_hard"
        assert len(rejected) >= 2

        bad_order = {
            "id": "bad2",
            "type": "sentence_order",
            "prompt_pt": "Ordene:",
            "full_sentence": "She is ready.",
            "expected_answer": "She is ready.",
        }
        is_ok, reason, _ = validate_ai_question_i1(bad_order, known)
        assert is_ok is False
        assert reason == "missing_tokens"

        bad_complete = {
            "id": "bad3",
            "type": "complete_word",
            "prompt_pt": "Complete:",
            "sentence": "She is ___.",
            "full_sentence": "She is ready.",
            "expected_answer": "ready",
        }
        is_ok, reason, _ = validate_ai_question_i1(bad_complete, known)
        assert is_ok is False
        assert reason == "missing_prefix"

        bad_translate = {
            "id": "bad4",
            "type": "translate_pt_en",
            "prompt_pt": "Traduza:",
            "full_sentence": "She works daily.",
            "expected_answer": "She works daily.",
        }
        is_ok, reason, _ = validate_ai_question_i1(bad_translate, known)
        assert is_ok is False
        assert reason == "missing_sentence_pt"


class TestBatchGenerationWithRetry:
    def test_retries_only_rejected_items_and_returns_10_valid_i1_questions(self):
        from tutor.ai_practice import build_practice_scope, generate_practice_batch

        known = {"she", "he", "they", "work", "study", "read", "book", "check", "be", "at", "in", "the", "for", "home", "room", "library", "class", "every", "day", "daily", "today", "ready", "his"}
        calls = {"n": 0, "prompts": []}

        def handler(request):
            calls["n"] += 1
            body = json.loads(request.content.decode("utf-8"))
            calls["prompts"].append(body["messages"][0]["content"])
            valid = _make_valid_questions()
            if calls["n"] == 1:
                # Corrupt 2 items with >= 2 unknown words
                batch = list(valid)
                batch[1] = {
                    "id": "q2",
                    "type": "translate_pt_en",
                    "prompt_pt": "Traduza:",
                    "sentence_pt": "Ela analisou tudo.",
                    "full_sentence": "She meticulously scrutinized unprecedented protocols.",
                    "expected_answer": "She meticulously scrutinized unprecedented protocols.",
                }
                batch[7] = {
                    "id": "q8",
                    "type": "error_correction",
                    "prompt_pt": "Corrija:",
                    "sentence": "He obliterate ambiguous conjectures.",
                    "full_sentence": "He obliterates ambiguous conjectures.",
                    "expected_answer": "He obliterates ambiguous conjectures.",
                }
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": batch})}}]})
            # Retry call returns 2 clean replacements
            replacements = [valid[1], valid[7]]
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": replacements})}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            transport=httpx.MockTransport(handler),
        )
        scope = build_practice_scope(PHASE_1_TOPICS, {"g01_pronouns_be"}, "g02_present_simple_3rd", [], None)
        batch, meta = generate_practice_batch(client, scope, known, count=10)
        assert calls["n"] == 2
        assert meta["retries_used"] == 1
        assert len(batch) == 10
        assert "scrutinized" in calls["prompts"][1].lower() or "meticulously" in calls["prompts"][1].lower()

    def test_unconfigured_ai_client_raises_value_error(self):
        from tutor.ai_practice import build_practice_scope, generate_practice_batch

        client = AIClient(api_key=None, provider="openrouter")
        scope = build_practice_scope(PHASE_1_TOPICS, set(), "g01_pronouns_be", [], None)
        with pytest.raises(ValueError):
            generate_practice_batch(client, scope, {"she", "be"}, count=10)

    def test_randomizes_question_order_while_keeping_all_types_and_avoiding_adjacent_repeats(self):
        import random
        from tutor.ai_practice import AI_PRACTICE_TYPES, build_practice_scope, generate_practice_batch

        known = {"she", "he", "they", "work", "study", "read", "book", "check", "be", "at", "in", "the", "for", "home", "room", "library", "class", "every", "day", "daily", "today", "ready", "his"}
        fixed_batch = _make_valid_questions()
        # Force a grouped order returned by the LLM: 2 fill_blank, 2 translate_pt_en, 2 error_correction, ...
        grouped_order = sorted(fixed_batch, key=lambda q: AI_PRACTICE_TYPES.index(q["type"]))
        captured_prompts = []

        def handler(request):
            body = json.loads(request.content.decode("utf-8"))
            captured_prompts.append(body["messages"][0]["content"])
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": grouped_order})}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            transport=httpx.MockTransport(handler),
        )
        scope = build_practice_scope(PHASE_1_TOPICS, {"g01_pronouns_be"}, "g02_present_simple_3rd", [], None)
        batch, _meta = generate_practice_batch(client, scope, known, count=10, rng=random.Random(42))

        assert len(batch) == 10
        assert [q["id"] for q in batch] == [f"aiq_{i}" for i in range(1, 11)]
        # Every question type must still be present
        assert {q["type"] for q in batch} == set(AI_PRACTICE_TYPES)
        # Order must differ from the grouped LLM order
        assert [q["type"] for q in batch] != [q["type"] for q in grouped_order]
        # No two consecutive questions share the same type
        assert all(batch[i]["type"] != batch[i + 1]["type"] for i in range(len(batch) - 1))
        # Prompt explicitly asks to include every type and vary the order
        assert "include every type at least once" in captured_prompts[0].lower()

    def test_backfills_missing_question_type_when_llm_returns_full_batch_without_all_types(self):
        import random
        from tutor.ai_practice import AI_PRACTICE_TYPES, build_practice_scope, generate_practice_batch

        known = {"she", "he", "they", "work", "study", "read", "book", "check", "be", "at", "in", "the", "for", "home", "room", "library", "class", "every", "day", "daily", "today", "ready", "his"}
        valid = _make_valid_questions()
        # Drop sentence_order (q4, q9) and duplicate fill_blank (q1, q6) so batch has 10 valid items but only 4 types
        missing_order_batch = [q for q in valid if q["type"] != "sentence_order"] + [
            dict(valid[0], id="q_extra1", sentence="He ___ at home today.", full_sentence="He works at home today."),
            dict(valid[5], id="q_extra2", sentence="We ___ ready for class.", full_sentence="We are ready for class."),
        ]
        calls = {"n": 0}

        def handler(request):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": missing_order_batch})}}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": [valid[3]]})}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            transport=httpx.MockTransport(handler),
        )
        scope = build_practice_scope(PHASE_1_TOPICS, {"g01_pronouns_be"}, "g02_present_simple_3rd", [], None)
        batch, meta = generate_practice_batch(client, scope, known, count=10, rng=random.Random(7))

        assert calls["n"] == 2
        assert meta["retries_used"] == 1
        assert len(batch) == 10
        assert {q["type"] for q in batch} == set(AI_PRACTICE_TYPES)
        assert all(batch[i]["type"] != batch[i + 1]["type"] for i in range(len(batch) - 1))


class TestAIGradingAndFallback:
    def test_grades_with_openrouter_and_falls_back_on_failure(self):
        from tutor.ai_practice import grade_ai_practice_answer

        q = _make_valid_questions()[1]  # translate_pt_en

        def ok_handler(request):
            payload = {
                "is_correct": False,
                "explanation_pt": "Com 'he', o verbo 'study' recebe -ies: 'studies'.",
                "corrected_answer": "He studies every day.",
                "b2_rewrite": "He dedicates time to studying on a daily basis.",
                "error_tag": "he_she_it",
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})

        client = AIClient(api_key="sk-or-v1-test", provider="openrouter", transport=httpx.MockTransport(ok_handler))
        res = grade_ai_practice_answer(client, q, "He study every day.", "A2")
        assert res["is_correct"] is False
        assert res["source"] == "openrouter"
        assert res["b2_rewrite"].startswith("He dedicates")
        assert res["error_tag"] == "he_she_it"

        def fail_handler(request):
            return httpx.Response(500, json={"error": "upstream"})

        bad_client = AIClient(api_key="sk-or-v1-test", provider="openrouter", transport=httpx.MockTransport(fail_handler))
        fb = grade_ai_practice_answer(bad_client, q, "He studies every day.", "A2")
        assert fb["is_correct"] is True
        assert fb["source"] == "deterministic_fallback"

    def test_handles_top_level_json_list_response_without_attribute_error(self):
        from tutor.ai_practice import build_practice_scope, generate_practice_batch, grade_ai_practice_answer

        known = {"she", "he", "they", "work", "study", "read", "book", "check", "be", "at", "in", "the", "for", "home", "room", "library", "class", "every", "day", "daily", "today", "ready", "his"}
        raw_list = _make_valid_questions()

        def list_handler(request):
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(raw_list)}}]})

        client = AIClient(api_key="sk-or-v1-test", provider="openrouter", transport=httpx.MockTransport(list_handler))
        scope = build_practice_scope(PHASE_1_TOPICS, {"g01_pronouns_be"}, "g02_present_simple_3rd", [], None)
        batch, _meta = generate_practice_batch(client, scope, known, count=10)
        assert len(batch) == 10

        # Non-dict JSON list must degrade gracefully on dict-expecting endpoints
        extra = client.generate_extra_i1("T", known, "reliable", "She reads a book.")
        assert extra["source"] == "local_fallback"
        assert client.evaluate_writing("p", "She reads.", "A2") is None
        fb = grade_ai_practice_answer(client, raw_list[1], "He studies every day.", "A2")
        assert fb["source"] == "deterministic_fallback"

    def test_complete_word_exposes_base_word_and_grades_suffix_with_prefix(self):
        from tutor.ai_practice import (
            assemble_complete_word,
            grade_ai_practice_answer,
            to_public_practice_question,
        )

        # Inflected word without explicit base_word derives lemma 'check' from 'checks'
        q = {
            "id": "aiq_cw",
            "type": "complete_word",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Complete a palavra:",
            "sentence": "She che___ the report daily.",
            "prefix": "che",
            "full_sentence": "She checks the report daily.",
            "expected_answer": "checks",
            "grammar_tags": ["he_she_it", "spelling"],
            "explanation_pt": "Com 'she', o verbo 'check' recebe -s: 'checks'.",
        }
        pub = to_public_practice_question(q, {"she", "the", "report", "daily", "check"})
        assert pub["base_word"] == "check"
        assert assemble_complete_word("che", "cks") == "checks"
        assert assemble_complete_word("che", "checks") == "checks"

        captured_prompts = []

        def ok_handler(request):
            body = json.loads(request.content.decode("utf-8"))
            captured_prompts.append(body["messages"][0]["content"])
            payload = {
                "is_correct": True,
                "explanation_pt": "Correto: 'checks' concorda com 'she'.",
                "corrected_answer": "checks",
                "b2_rewrite": "She reviews the report every day.",
                "error_tag": "he_she_it",
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})

        client = AIClient(api_key="sk-or-v1-test", provider="openrouter", transport=httpx.MockTransport(ok_handler))
        res = grade_ai_practice_answer(client, q, "cks", "A2")
        assert res["is_correct"] is True
        assert res["evaluated_answer"] == "checks"
        assert "base word shown to student: check" in captured_prompts[0].lower()
        assert "resulting complete word" in captured_prompts[0].lower()
        assert "'checks'" in captured_prompts[0].lower()

        # Deterministic fallback also accepts suffix 'cks'
        def fail_handler(request):
            return httpx.Response(500, json={"error": "upstream"})

        bad_client = AIClient(api_key="sk-or-v1-test", provider="openrouter", transport=httpx.MockTransport(fail_handler))
        fb = grade_ai_practice_answer(bad_client, q, "cks", "A2")
        assert fb["is_correct"] is True
        assert fb["evaluated_answer"] == "checks"

    def test_public_practice_question_provides_base_word_and_neutral_hard_prompt(self):
        from tutor.ai_practice import to_public_practice_question

        fill_q = {
            "id": "aiq_fb",
            "type": "fill_blank",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": "Conjugue o verbo (work):",
            "sentence": "She ___ every day.",
            "full_sentence": "She works every day.",
            "expected_answer": "works",
            "grammar_tags": ["he_she_it"],
        }
        pub_fill = to_public_practice_question(fill_q, {"she", "every", "day", "work"})
        assert pub_fill["base_word"] == "work"
        assert pub_fill["prompt_hard_pt"] == "Complete a lacuna:"
        assert "work" not in pub_fill["prompt_hard_pt"].lower()

        cw_q = {
            "id": "aiq_cw2",
            "type": "complete_word",
            "topic_id": "g02_present_simple_3rd",
            "prompt_pt": 'Complete a palavra usando "check":',
            "sentence": "He che___ his schedule.",
            "prefix": "che",
            "full_sentence": "He checks his schedule.",
            "expected_answer": "checks",
            "grammar_tags": ["he_she_it"],
        }
        pub_cw = to_public_practice_question(cw_q, {"he", "his", "schedule", "check"})
        assert pub_cw["base_word"] == "check"
        assert pub_cw["prompt_hard_pt"] == "Complete a palavra:"
        assert "check" not in pub_cw["prompt_hard_pt"].lower()


class TestAIPracticeAPIContract:
    def test_start_requires_configured_ai(self, tmp_path):
        app = create_app(db_path=tmp_path / "noai.db")
        app.config["TESTING"] = True
        client = app.test_client()
        res = client.post("/api/ai-practice/start", json={})
        assert res.status_code == 400
        assert "configur" in res.get_json()["error"].lower()

    def test_start_accepts_custom_count_and_rejects_invalid_values(self, tmp_path):
        app = create_app(db_path=tmp_path / "count.db")
        app.config["TESTING"] = True
        store = app.config["STORAGE"]
        store.set_settings(ai_provider="openrouter", api_key="sk-or-v1-mock", ai_enabled=True)

        def handler(request):
            # Return 5 valid questions covering all 5 types
            five = _make_valid_questions()[:5]
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps({"questions": five})}}]},
            )

        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(handler),
        )
        client = app.test_client()

        for bad in (0, -5, 31, "abc", True):
            r_bad = client.post("/api/ai-practice/start", json={"count": bad})
            assert r_bad.status_code == 400

        res = client.post("/api/ai-practice/start", json={"count": 5})
        assert res.status_code == 200
        data = res.get_json()
        assert len(data["questions"]) == 5
        assert data["meta"]["requested"] == 5
        assert len({q["type"] for q in data["questions"]}) == 5

    def test_full_10_question_flow_adds_errors_to_srs_and_updates_streak_only(self, tmp_path):
        app = create_app(db_path=tmp_path / "ai.db")
        app.config["TESTING"] = True
        store = app.config["STORAGE"]
        store.set_settings(ai_provider="openrouter", api_key="sk-or-v1-mock", ai_enabled=True)

        def handler(request):
            body = json.loads(request.content.decode("utf-8"))
            prompt_text = body["messages"][0]["content"]
            if "generate" in prompt_text.lower() or "questions" in prompt_text.lower():
                return httpx.Response(
                    200,
                    json={"choices": [{"message": {"content": json.dumps({"questions": _make_valid_questions()})}}]},
                )
            # Grading call
            is_wrong = "WRONG" in prompt_text
            payload = {
                "is_correct": not is_wrong,
                "explanation_pt": "Verifique a concordancia de terceira pessoa." if is_wrong else "Resposta correta.",
                "corrected_answer": "He studies every day.",
                "b2_rewrite": "He studies consistently each day.",
                "error_tag": "he_she_it",
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})

        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(handler),
        )

        client = app.test_client()
        start = client.post("/api/ai-practice/start", json={})
        assert start.status_code == 200
        data = start.get_json()
        sid = data["session_id"]
        questions = data["questions"]
        assert len(questions) == 10
        for q in questions:
            assert "expected_answer" not in q
            assert "full_sentence" not in q
        # Ensure annotated i+1 tokens exist on English sentence items
        assert any("tokens_analysis" in q for q in questions)

        # Submit 1 wrong answer -> must enqueue an SRS error card
        ans_wrong = client.post(
            f"/api/ai-practice/{sid}/answer",
            json={"question_id": questions[0]["id"], "answer": "WRONG"},
        )
        assert ans_wrong.status_code == 200
        wdata = ans_wrong.get_json()
        assert wdata["is_correct"] is False
        assert wdata["added_to_srs"] is True
        assert wdata["source"] == "openrouter"
        srs_cards = store.get_all_srs_cards()
        assert any(c.item_type == "error" for c in srs_cards)

        # Submit remaining 9 answers as correct
        for q in questions[1:]:
            r = client.post(
                f"/api/ai-practice/{sid}/answer",
                json={"question_id": q["id"], "answer": "ok answer"},
            )
            assert r.status_code == 200
            assert r.get_json()["is_correct"] is True

        comp = client.post(f"/api/ai-practice/{sid}/complete")
        assert comp.status_code == 200
        cdata = comp.get_json()
        assert cdata["correct_count"] == 9
        assert cdata["total"] == 10
        assert cdata["srs_added_count"] == 1

        # Streak updated, but Phase 1 topic mastery NOT bypassed!
        state = client.get("/api/state").get_json()
        assert state["profile"]["streak_days"] >= 1
        assert state["mastered_topics_count"] == 0

    def test_starter_tokens_and_build_practice_hint_for_all_types(self):
        from tutor.ai_practice import build_practice_hint, to_public_practice_question

        order_q = {
            "id": "q_ord",
            "type": "sentence_order",
            "prompt_pt": "Ordene:",
            "tokens": ["daily.", "reads", "She"],
            "expected_answer": "She reads daily.",
            "full_sentence": "She reads daily.",
            "grammar_tags": ["word_order"],
        }
        pub = to_public_practice_question(order_q, {"she", "read", "daily"})
        assert pub["starter_tokens"] == ["She", "reads"]
        assert "She" in build_practice_hint(order_q)

        fill_q = {
            "type": "fill_blank",
            "expected_answer": "works",
            "base_word": "work",
            "grammar_tags": ["he_she_it"],
        }
        assert "work" in build_practice_hint(fill_q)
        assert "w" in build_practice_hint({"type": "fill_blank", "expected_answer": "works"})
        assert "t" in build_practice_hint({"type": "fill_blank", "expected_answer": "two words"})

        comp_q = {
            "type": "complete_word",
            "prefix": "che",
            "base_word": "check",
            "expected_answer": "checks",
        }
        comp_hint = build_practice_hint(comp_q)
        assert "check" in comp_hint
        assert "3" in comp_hint
        assert "0" in build_practice_hint({"type": "complete_word", "prefix": "che", "expected_answer": ""})

        err_q = {
            "type": "error_correction",
            "explanation_pt": "Verifique a terceira pessoa. Depois revise.",
            "grammar_tags": ["he_she_it"],
        }
        assert "Verifique a terceira pessoa" in build_practice_hint(err_q)
        assert "concordância" in build_practice_hint({"type": "error_correction"}).lower()

        trans_q = {
            "type": "translate_pt_en",
            "expected_answer": "She reads every morning.",
            "base_word": "read",
        }
        trans_hint = build_practice_hint(trans_q)
        assert "She" in trans_hint
        assert "read" in trans_hint
        assert "4" in trans_hint
        assert "She" in build_practice_hint({"type": "translate_pt_en", "expected_answer": "She reads."})

        assert "Revise" in build_practice_hint({"type": "unknown_type", "explanation_pt": ""})
        assert "Dica" in build_practice_hint({"type": "unknown_type", "explanation_pt": "Dica direta. Extra."})

    def test_translate_pt_en_fallback_does_not_mark_valid_synonym_wrong(self):
        """Regression test for 'We are at the university' vs 'We are at college.' under AI fallback."""
        from tutor.ai_practice import grade_ai_practice_answer

        client = AIClient(
            api_key="sk-fail",
            provider="openrouter",
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "429"}})),
        )
        q = {
            "id": "aiq_tr",
            "type": "translate_pt_en",
            "prompt_pt": "Traduza para o inglês:",
            "sentence_pt": "Nós estamos na faculdade.",
            "expected_answer": "We are at college.",
            "full_sentence": "We are at college.",
            "explanation_pt": "O pronome 'We' exige a forma 'are'.",
            "grammar_tags": ["to_be"],
        }
        # Exact match still succeeds
        exact = grade_ai_practice_answer(client, q, "we are at college", "A2")
        assert exact["is_correct"] is True
        assert exact.get("needs_ai_review") is not True

        # Non-exact translation when AI is down -> pending review, NOT marked wrong!
        alt = grade_ai_practice_answer(client, q, "We are at the university", "A2")
        assert alt["source"] == "deterministic_fallback"
        assert alt["is_correct"] is None
        assert alt["needs_ai_review"] is True
        assert alt["error_tag"] == ""
        assert "indisponível" in alt["explanation"].lower()
        assert "at college" in alt["correct_answer"].lower()
