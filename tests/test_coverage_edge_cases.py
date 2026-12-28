"""Targeted unit and API edge-case tests bringing tutor/ coverage to 100%."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tutor.ai_client import AIClient, FailoverAIClient, _parse_json_text
from tutor.ai_practice import (
    AI_PRACTICE_TYPES,
    assemble_complete_word,
    build_practice_scope,
    generate_practice_batch,
    validate_ai_question_i1,
)
from tutor.curriculum_data import PHASE_1_TOPICS, get_topic_by_id
from tutor.evaluator import evaluate_exercise
from tutor.models import Exercise, SRSCard
from tutor.progression import (
    get_language_mode,
    get_remedial_exercise,
    select_lesson_exercises,
)
from tutor.srs import get_due_cards, schedule_review
from tutor.storage import Storage
from tutor.tokenizer import expand_to_lemmas, is_proper_noun_token, lemmatize
from tutor.web import _find_exercise, _seed_initial_vocab, create_app


class TestSmallModuleEdgeCases:
    def test_get_topic_by_id_raises_for_unknown(self):
        with pytest.raises(KeyError):
            get_topic_by_id("nonexistent_topic")

    def test_progression_remedial_and_language_mode_edges(self):
        topic = PHASE_1_TOPICS[0]
        # Fewer than 2 attempts -> None
        assert get_remedial_exercise(topic, [{"is_correct": False}], set()) is None
        # Only 1 attempt when already all remedial IDs used -> None
        remedial_ids = {ex.id for ex in topic.exercises if ex.remedial}
        assert (
            get_remedial_exercise(
                topic,
                [{"is_correct": False}, {"is_correct": False}],
                remedial_ids,
            )
            is None
        )
        # Zero total topics -> pt_explanations
        assert get_language_mode(0, 0) == "pt_explanations"
        # Recycling concept selection exercised with mastered prerequisite
        selected, _ = select_lesson_exercises(
            topic=PHASE_1_TOPICS[1],
            all_topics=PHASE_1_TOPICS,
            mastered_ids={PHASE_1_TOPICS[0].id},
            known_words={"she", "he", "be", "work", "study", "every", "day", "in", "the", "office", "at", "night", "new", "schedule", "have", "busy", "today", "always", "check", "his"},
            limit=5,
        )
        assert selected

    def test_srs_naive_timestamps_and_long_interval_ease_scaling(self):
        naive_past = (datetime.now(timezone.utc) - timedelta(days=1)).replace(tzinfo=None).isoformat()
        card = SRSCard(
            item_key="vocab:scale",
            item_type="vocab",
            prompt="scale",
            answer="escala",
            interval_days=14,
            ease_factor=2.5,
            repetitions=10,
            lapses=0,
            due_at=naive_past,
        )
        due = get_due_cards([card], now=datetime.now(timezone.utc))
        assert len(due) == 1
        updated = schedule_review(card, is_correct=True, now=datetime.now(timezone.utc).replace(tzinfo=None))
        assert updated.interval_days > 14

    def test_tokenizer_lemmatize_and_proper_noun_branches(self):
        assert lemmatize("") == ""
        assert lemmatize("cat's") == "cat"
        assert lemmatize("marries") == "marry"
        assert lemmatize("boxes") == "box"
        assert lemmatize("echoes") == "echo"
        assert lemmatize("fried") == "fry"
        assert lemmatize("grabbed") == "grab"
        assert lemmatize("grabbing") == "grab"
        assert lemmatize("baking") == "bake"
        assert expand_to_lemmas("") == []
        # Proper noun acronym and mid-sentence capitalized token not in PROPER_NOUNS
        assert is_proper_noun_token("NASA", is_sentence_start=True) is True
        assert is_proper_noun_token("Zaphod", is_sentence_start=False) is True

    def test_evaluator_free_write_all_issue_branches_and_empty_non_free(self):
        ex_fw = Exercise(
            id="fw_edge",
            type="free_write",
            prompt_pt="Escreva:",
            prompt_en="Write:",
            sentence="",
            expected_answer="She checks her email daily.",
            explanation_pt="Revise.",
            target_word="reliable",
        )
        res = evaluate_exercise(ex_fw, "she don't recieve não")
        assert res.is_correct is False
        assert "muito curta" not in res.explanation
        assert "Ortografia" in res.explanation
        assert "maiuscula" in res.explanation
        assert "pontuacao" in res.explanation
        assert "doesn't" in res.explanation
        assert "ingles" in res.explanation
        assert "reliable" in res.explanation

        short = evaluate_exercise(ex_fw, "Hi.")
        assert short.is_correct is False
        assert "muito curta" in short.explanation

        ex_fb = Exercise(
            id="fb_empty",
            type="fill_blank",
            prompt_pt="Complete:",
            prompt_en="Complete:",
            sentence="She ___ here.",
            expected_answer="is",
            explanation_pt="Use is.",
        )
        empty = evaluate_exercise(ex_fb, "   ")
        assert empty.is_correct is False
        assert empty.error_type == "empty"


class TestAIPracticeAndClientEdgeCases:
    def test_ai_practice_validation_and_batch_edges(self):
        assert assemble_complete_word("", "abc") == "abc"
        assert validate_ai_question_i1("not-a-dict", set()) == (False, "invalid_object", [])
        assert validate_ai_question_i1({"type": "unknown_type"}, set()) == (False, "unsupported_type", [])
        assert validate_ai_question_i1({"type": "fill_blank", "expected_answer": ""}, set()) == (
            False,
            "missing_expected_answer",
            [],
        )
        assert validate_ai_question_i1(
            {"type": "complete_word", "prefix": "ch", "expected_answer": "check", "sentence": ""},
            set(),
        ) == (False, "missing_sentence", [])
        assert validate_ai_question_i1(
            {"type": "fill_blank", "expected_answer": "is", "sentence": ""},
            set(),
        ) == (False, "missing_sentence", [])
        # When sentence is non-empty and full_sentence omitted, falls back cleanly
        ok, _, _ = validate_ai_question_i1(
            {"type": "fill_blank", "expected_answer": "is", "sentence": "She is ready."},
            {"she", "be", "ready"},
        )
        assert ok is True
        # Empty full_sentence on translate_pt_en with whitespace expected -> missing_full_sentence
        assert validate_ai_question_i1(
            {"type": "translate_pt_en", "sentence_pt": "Ola", "expected_answer": "   ", "full_sentence": ""},
            set(),
        )[0] is False
        # Direct _normalize_question fallback for full_sentence
        from tutor.ai_practice import _normalize_question, _shuffle_questions_varied
        import random

        norm = _normalize_question({"type": "translate_pt_en", "expected_answer": "She works."}, 0)
        assert norm["full_sentence"] == "She works."
        assert _shuffle_questions_varied([norm], random.Random(1))[0]["id"] == "aiq_1"
        # Smart mix scope with no mastered and no next topic picks first topic
        scope_empty = build_practice_scope(PHASE_1_TOPICS, set(), None, [])
        assert scope_empty["topics"] == [PHASE_1_TOPICS[0]]
        # Missing full_sentence branch via blank sentence after bypassing strip check
        assert validate_ai_question_i1(
            {"type": "fill_blank", "expected_answer": "is", "sentence": "   ", "full_sentence": ""},
            set(),
        ) == (False, "missing_sentence", [])

    def test_generate_practice_batch_retry_empty_and_bad_items(self):
        known = {"she", "be", "ready"}
        calls = {"n": 0}

        def handler_none(req):
            return httpx.Response(500, json={"error": {"message": "fail"}})

        bad_client = AIClient(api_key="k", provider="openrouter", transport=httpx.MockTransport(handler_none))
        scope = build_practice_scope(PHASE_1_TOPICS, set(), "g01_pronouns_be", [])
        with pytest.raises(RuntimeError):
            generate_practice_batch(bad_client, scope, known, count=2)

        def handler_retry_fail(req):
            calls["n"] += 1
            if calls["n"] == 1:
                items = [
                    {
                        "id": "q1",
                        "type": "fill_blank",
                        "prompt_pt": "Complete:",
                        "sentence": "She is ready.",
                        "full_sentence": "She is ready.",
                        "expected_answer": "is",
                    },
                    {
                        "id": "q2",
                        "type": "fill_blank",
                        "prompt_pt": "Complete:",
                        "sentence": "She scrutinized ambiguous conjectures.",
                        "full_sentence": "She scrutinized ambiguous conjectures.",
                        "expected_answer": "scrutinized",
                    },
                ]
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": items})}}]})
            return httpx.Response(500, json={"error": {"message": "retry fail"}})

        c2 = AIClient(api_key="k", provider="openrouter", transport=httpx.MockTransport(handler_retry_fail))
        batch, meta = generate_practice_batch(c2, scope, known, count=2, max_retries=1)
        assert len(batch) == 1
        assert meta["retries_used"] == 1

        # Backfill branch skips invalid or wrong-type items cleanly
        calls3 = {"n": 0}
        valid_items = [
            {
                "id": f"q{i}",
                "type": "fill_blank",
                "prompt_pt": "Complete:",
                "sentence": "She is ready.",
                "full_sentence": "She is ready.",
                "expected_answer": "is",
            }
            for i in range(5)
        ]

        def handler_backfill_skip(req):
            calls3["n"] += 1
            if calls3["n"] == 1:
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": valid_items})}}]})
            replacements = [
                {
                    "id": "bad_hard",
                    "type": "sentence_order",
                    "tokens": ["scrutinized", "conjectures."],
                    "full_sentence": "She scrutinized ambiguous conjectures.",
                    "expected_answer": "She scrutinized ambiguous conjectures.",
                },
                {
                    "id": "wrong_type",
                    "type": "fill_blank",
                    "prompt_pt": "Complete:",
                    "sentence": "She is ready.",
                    "full_sentence": "She is ready.",
                    "expected_answer": "is",
                },
            ]
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": replacements})}}]})

        c3 = AIClient(api_key="k", provider="openrouter", transport=httpx.MockTransport(handler_backfill_skip))
        b3, _ = generate_practice_batch(c3, scope, known, count=5, max_retries=1)
        assert len(b3) == 5

    def test_grade_complete_word_without_prefix(self):
        client = AIClient(
            api_key="k",
            provider="openrouter",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"is_correct": True})}}]})
            ),
        )
        res = client.grade_practice_answer(
            {"type": "complete_word", "prefix": "", "expected_answer": "check"},
            "check",
            "A2",
        )
        assert res["is_correct"] is True

    def test_ai_client_parsing_errors_and_failover_paths(self):
        assert _parse_json_text("") is None
        assert _parse_json_text("plain text without fence") is None
        assert _parse_json_text("```json\n{bad json\n```") is None

        # Top-level message error & non-JSON text error & 500 default message
        c_msg = AIClient(
            api_key="k",
            provider="openrouter",
            transport=httpx.MockTransport(lambda req: httpx.Response(500, json={"message": "Top-level fail"})),
        )
        r1 = c_msg.test_connection()
        assert r1["detail"] == "Top-level fail"
        assert "HTTP 500" in r1["message"]

        c_txt = AIClient(
            api_key="k",
            provider="openrouter",
            transport=httpx.MockTransport(lambda req: httpx.Response(502, text="Gateway raw error")),
        )
        r2 = c_txt.test_connection()
        assert r2["detail"] == "Gateway raw error"

        # Unconfigured client _call_json and methods return None
        unconf = AIClient(api_key=None, provider="openrouter")
        assert unconf._call_json("hi") is None
        assert unconf.last_error_reason == "missing_key"
        assert unconf.evaluate_writing("p", "hello", "A2") is None
        assert unconf.generate_practice_questions(5, [], set(), [], [], [], list(AI_PRACTICE_TYPES)) is None
        assert unconf.grade_practice_answer({"type": "fill_blank"}, "x", "A2") is None

        # Invalid JSON from OpenRouter and Gemini
        c_bad_or = AIClient(
            api_key="k",
            provider="openrouter",
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})),
        )
        assert c_bad_or._call_json("hi") is None
        assert c_bad_or.last_error_reason == "invalid_json"

        c_bad_gem = AIClient(
            api_key="k",
            provider="gemini",
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]})),
        )
        assert c_bad_gem._call_json("hi") is None
        assert c_bad_gem.last_error_reason == "invalid_json"

        # Generic exception in _call_json
        def boom(req):
            raise RuntimeError("socket exploded with secret-k")

        c_boom = AIClient(api_key="secret-k", provider="openrouter", transport=httpx.MockTransport(boom))
        assert c_boom._call_json("hi") is None
        assert c_boom.last_error_reason == "network_error"
        assert "[oculta]" in c_boom.last_error_detail

        # FailoverAIClient success on primary for evaluate/generate/grade + last_error_detail
        def ok_primary(req):
            prompt = json.loads(req.content.decode("utf-8"))["messages"][0]["content"]
            if "generate exactly" in prompt.lower():
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"questions": [{"id": "q1"}]})}}]})
            if "student answer:" in prompt.lower():
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"is_correct": True})}}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"grammar_spelling": "ok", "naturalness_vocab": "ok", "b2_rewrite": "ok"})}}]})

        primary = AIClient(api_key="k1", provider="openrouter", transport=httpx.MockTransport(ok_primary))
        secondary = AIClient(api_key="k2", provider="gemini", transport=httpx.MockTransport(boom))
        fc = FailoverAIClient(primary, secondary)
        assert fc.evaluate_writing("p", "She reads.", "A2") is not None
        assert fc.generate_practice_questions(1, [], set(), [], [], [], ["fill_blank"]) is not None
        assert fc.grade_practice_answer({"type": "fill_blank"}, "is", "A2") is not None
        assert fc.last_error_detail == ""

        # FailoverAIClient aggregates both failed details
        f_both = FailoverAIClient(
            AIClient(api_key="k1", provider="openrouter", transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "or limit"}}))),
            AIClient(api_key="k2", provider="gemini", transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "gem limit"}}))),
        )
        assert f_both.grade_practice_answer({"type": "fill_blank"}, "is", "A2") is None
        assert "openrouter: or limit" in f_both.last_error_detail
        assert "gemini: gem limit" in f_both.last_error_detail


class TestStorageAndWebEdgeCases:
    def test_storage_legacy_gemini_migration_and_error_branches(self, tmp_path):
        db = tmp_path / "gem_mig.db"
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                """
                CREATE TABLE settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    gemini_api_key TEXT,
                    ai_provider TEXT NOT NULL DEFAULT 'gemini',
                    ai_model TEXT NOT NULL DEFAULT 'gemini-2.5-flash-lite',
                    api_key TEXT,
                    ai_enabled INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.execute(
                "INSERT INTO settings (id, gemini_api_key, ai_provider, ai_model, api_key, ai_enabled) "
                "VALUES (1, 'AIzaLegacy', 'gemini', 'gemini-2.5-flash-lite', 'AIzaLegacy', 1)"
            )
            conn.commit()
        store = Storage(db)
        assert store.get_settings_internal()["gemini_direct_api_key"] == "AIzaLegacy"
        assert store.get_settings_internal()["gemini_model"] == "gemini-2.5-flash-lite"

        # Invalid provider values & invalid vocab status
        with pytest.raises(ValueError):
            store.set_settings(ai_provider="bogus")
        with pytest.raises(ValueError):
            store.set_settings(primary_provider="bogus")
        with pytest.raises(ValueError):
            store.set_settings(secondary_provider="bogus")
        # Clear gemini only + legacy gemini key/model updates
        store.set_settings(clear_api_key=True, clear_provider="gemini")
        assert store.get_settings_internal()["gemini_direct_api_key"] is None
        store.set_settings(ai_provider="gemini", api_key="AIzaNew", ai_model="gemini-2.5-pro")
        assert store.get_settings_internal()["gemini_direct_api_key"] == "AIzaNew"
        assert store.get_settings_internal()["gemini_model"] == "gemini-2.5-pro"

        # Corrupt primary/secondary in DB normalize cleanly
        with sqlite3.connect(str(db)) as conn:
            conn.execute("UPDATE settings SET primary_provider='invalid', secondary_provider='invalid' WHERE id=1")
            conn.commit()
        norm = store.get_settings_internal()
        assert norm["primary_provider"] == "openrouter"
        assert norm["secondary_provider"] == "none"

        # Streak reset when gap > 1 day
        two_days_ago = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
        with sqlite3.connect(str(db)) as conn:
            conn.execute("UPDATE profile SET streak_days = 5, last_study_date = ? WHERE id = 1", (two_days_ago,))
            conn.commit()
        assert store.record_study_day()["streak_days"] == 1

        # Missing rows return None / no-op safely
        assert store.get_word("missing_lemma") is None
        with pytest.raises(ValueError):
            store.set_word_status("x", "invalid_status")
        store.set_word_status("brandnew", "known", pt_meaning="novo")
        assert store.get_word("brandnew")["status"] == "known"
        store.reset_topic_progress()
        assert store.get_session("missing") is None
        store.mark_hint_used("missing", "e1")
        store.append_exercise_to_session("missing", "e1")
        assert store.get_srs_card("missing") is None
        assert store.get_ai_practice_session("missing") is None
        store.record_ai_practice_answer("missing", "q1", {})

        # Recent error tags includes AI practice errors
        sid = store.create_ai_practice_session(None, [], {})
        store.record_ai_practice_answer(sid, "q1", {"is_correct": False, "error_tag": "spelling"}, increment_srs=True)
        assert "spelling" in store.get_recent_error_tags()

    def test_web_404_400_502_and_helper_branches(self, tmp_path):
        app = create_app(db_path=tmp_path / "web_edge.db")
        app.config["TESTING"] = True
        store = app.config["STORAGE"]

        # Direct helper checks
        _seed_initial_vocab(store, mastered_ids={"g01_pronouns_be"})
        with pytest.raises(KeyError):
            _find_exercise("g01_pronouns_be", "nonexistent_ex")

        # All topics mastered -> next_topic_id falls back to last topic
        for t in PHASE_1_TOPICS:
            store.set_topic_progress(t.id, status="mastered", best_score=1.0, increment_attempts=False)
        client = app.test_client()
        st = client.get("/api/state").get_json()
        assert st["next_topic_id"] == PHASE_1_TOPICS[-1].id

        # 404/400 endpoints
        assert client.post("/api/lessons/unknown/start").status_code == 404
        assert client.post("/api/sessions/missing/hint", json={"exercise_id": "x"}).status_code == 404
        start = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        sid = start["session_id"]
        assert client.post(f"/api/sessions/{sid}/hint", json={"exercise_id": "bad"}).status_code == 404
        assert client.post("/api/sessions/missing/answer", json={"exercise_id": "x", "answer": "a"}).status_code == 404
        assert client.post(f"/api/sessions/{sid}/answer", json={"exercise_id": "bad", "answer": "a"}).status_code == 404
        assert client.post("/api/sessions/missing/complete").status_code == 404
        assert client.post("/api/vocabulary/toggle", json={"lemma": "", "status": "known"}).status_code == 400
        assert client.post("/api/vocabulary/toggle", json={"lemma": "book", "status": "bad"}).status_code == 400
        assert client.post("/api/lessons/unknown/extra-i1").status_code == 404
        assert client.post("/api/ai-practice/missing/answer", json={"question_id": "q1", "answer": "a"}).status_code == 404
        assert client.post("/api/ai-practice/missing/complete").status_code == 404
        assert client.post("/api/reviews/answer", json={"item_key": "missing", "is_correct": True}).status_code == 404
        assert client.post("/api/settings", json={"ai_provider": "invalid"}).status_code == 400
        assert client.post("/api/settings/test", json={"ai_provider": "invalid"}).status_code == 400

        # Exercise fallback when all words toggled unknown
        store.seed_vocabulary([("punctual", "pontual", "adj", "A2", "unknown")], overwrite=True)
        for row in store.list_vocabulary(limit=600):
            store.set_word_status(row["lemma"], "unknown")
        start_fb = client.post("/api/lessons/g01_pronouns_be/start")
        assert start_fb.status_code == 200
        assert start_fb.get_json()["exercises"]

        # free_write with AI enrichment + secondary-only client + 502 error paths
        store.set_settings(
            primary_provider="openrouter",
            secondary_provider="gemini",
            gemini_direct_api_key="AIzaSecOnly",
            ai_enabled=True,
        )
        # Clear OpenRouter to hit secondary-only branch
        store.set_settings(clear_api_key=True, clear_provider="openrouter")
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "grammar_spelling": "OK.",
                                                    "naturalness_vocab": "OK.",
                                                    "b2_rewrite": "She writes concisely.",
                                                }
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )
            ),
        )
        # Find a topic that has a free_write exercise
        fw_topic = next(t for t in PHASE_1_TOPICS if any(e.type == "free_write" for e in t.exercises))
        fw_ex = next(e for e in fw_topic.exercises if e.type == "free_write")
        fw_sid = store.create_session(fw_topic.id, [fw_ex.id])
        fw_res = client.post(
            f"/api/sessions/{fw_sid}/answer",
            json={"exercise_id": fw_ex.id, "answer": "She studies every day."},
        ).get_json()
        assert fw_res["source"] == "gemini"
        assert fw_res["writing_feedback"]["b2_rewrite"] == "She writes concisely."

        # Default (no AI_CLIENT_FACTORY) AIClient instantiation branch via test_connection mock
        del app.config["AI_CLIENT_FACTORY"]
        # Patch _instantiate_provider_client behavior indirectly: empty key returns 400; with factory returning fail -> 502
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "Quota full"}})),
        )
        r_502 = client.post("/api/ai-practice/start", json={"count": None})
        assert r_502.status_code == 502
        assert "detail" in r_502.get_json()

        # AI returns empty list -> 502
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": json.dumps({"questions": [{"type": "bad"}]})}]}}]},
                )
            ),
        )
        r_empty = client.post("/api/ai-practice/start", json={})
        assert r_empty.status_code == 502

        # Unknown question id in existing AI practice session -> 404
        ai_sid = store.create_ai_practice_session(None, [{"id": "aiq_1", "type": "fill_blank", "prompt_pt": "x", "expected_answer": "is"}], {})
        assert client.post(f"/api/ai-practice/{ai_sid}/answer", json={"question_id": "missing", "answer": "a"}).status_code == 404

        # Gemini test with OpenRouter vendor/model falls back to DEFAULT_GEMINI_MODEL
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})),
        )
        gem_res = client.post("/api/settings/test", json={"ai_provider": "gemini", "ai_model": "vendor/bad", "api_key": "AIzaOk"}).get_json()
        assert gem_res["valid"] is True
        assert "/" not in gem_res["model"]

        # Direct _build_ai_client with no factory and no keys
        del app.config["AI_CLIENT_FACTORY"]
        store.set_settings(clear_api_key=True, ai_enabled=True)
        from tutor.web import _build_ai_client, _instantiate_provider_client

        assert _build_ai_client(store, app).is_configured is False
        assert _instantiate_provider_client("openrouter", "k", "m", app).is_configured is True
