"""Integration workflow tests exercising Storage, progression, tokenizer, evaluator, SRS, AI practice, and Flask API."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tutor.ai_client import AIClient
from tutor.web import create_app


G01_CORRECT = {
    "g01_e1": "is",
    "g01_e2": "is",
    "g01_e3": "Is she in the library?",
    "g01_e4": "They are ready for the class.",
}

G02_CORRECT = {
    "g02_e1": "works",
    "g02_e2": "studies",
    "g02_e3": "She has a busy schedule today.",
    "g02_e4": "He always checks his schedule.",
}


def _complete_lesson(client, topic_id, answers_map):
    start = client.post(f"/api/lessons/{topic_id}/start")
    assert start.status_code == 200
    payload = start.get_json()
    sid = payload["session_id"]
    for ex in payload["exercises"]:
        ans = client.post(
            f"/api/sessions/{sid}/answer",
            json={"exercise_id": ex["id"], "answer": answers_map[ex["id"]]},
        )
        assert ans.status_code == 200
        assert ans.get_json()["is_correct"] is True
    comp = client.post(f"/api/sessions/{sid}/complete")
    assert comp.status_code == 200
    return payload, comp.get_json()


@pytest.mark.integration
class TestCumulativeProgressionIntegration:
    def test_diagnostic_failure_remedial_mastery_and_he_she_it_recycling(self, tmp_path):
        app = create_app(db_path=tmp_path / "journey.db")
        app.config["TESTING"] = True
        client = app.test_client()

        # 1. Diagnostic 0/5 -> starts at A2, g01 unlocked, g02/g03 locked
        diag = client.post(
            "/api/diagnostic/submit",
            json={"answers": {"d1": "work", "d2": "bad", "d3": "live", "d4": "x", "d5": "bad"}},
        )
        assert diag.status_code == 200
        assert diag.get_json()["cefr_level"] == "A2"

        lessons = client.get("/api/lessons").get_json()["phase_1"]
        status_by_id = {t["id"]: t["status"] for t in lessons}
        assert status_by_id["g01_pronouns_be"] == "unlocked"
        assert status_by_id["g02_present_simple_3rd"] == "locked"
        assert status_by_id["g03_negatives_questions"] == "locked"

        # Trying to start locked g02 must fail
        assert client.post("/api/lessons/g02_present_simple_3rd/start").status_code == 400

        # 2. Fail g01 intentionally (hint + 2 consecutive errors -> remedial triggered)
        start_fail = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        sid_fail = start_fail["session_id"]
        exs = start_fail["exercises"]
        client.post(f"/api/sessions/{sid_fail}/hint", json={"exercise_id": exs[0]["id"]})
        client.post(
            f"/api/sessions/{sid_fail}/answer",
            json={"exercise_id": exs[0]["id"], "answer": G01_CORRECT[exs[0]["id"]]},
        )
        client.post(
            f"/api/sessions/{sid_fail}/answer",
            json={"exercise_id": exs[1]["id"], "answer": "wrong"},
        )
        err2 = client.post(
            f"/api/sessions/{sid_fail}/answer",
            json={"exercise_id": exs[2]["id"], "answer": "wrong"},
        ).get_json()
        assert err2["remedial_exercise"] is not None
        assert err2["remedial_exercise"]["remedial"] is True
        comp_fail = client.post(f"/api/sessions/{sid_fail}/complete").get_json()
        assert comp_fail["mastered"] is False
        assert comp_fail["score"] < 0.8

        # 3. Retry g01 cleanly -> 100% mastered, promotes 'punctual', unlocks g02
        _p1, comp1 = _complete_lesson(client, "g01_pronouns_be", G01_CORRECT)
        assert comp1["mastered"] is True
        assert "g02_present_simple_3rd" in comp1["unlocked_topics"]
        punctual = client.get("/api/vocabulary?q=punctual").get_json()["items"]
        assert punctual[0]["status"] == "known"

        # 4. Master g02 (he/she/it) -> unlocks g03
        _p2, comp2 = _complete_lesson(client, "g02_present_simple_3rd", G02_CORRECT)
        assert comp2["mastered"] is True
        assert "g03_negatives_questions" in comp2["unlocked_topics"]

        # 5. Start g03 -> must recycle 'he_she_it' explicitly in metadata and exercises
        g03 = client.post("/api/lessons/g03_negatives_questions/start").get_json()
        assert "he_she_it" in g03["recycled_concepts"]
        assert any("he_she_it" in ex["grammar_tags"] for ex in g03["exercises"])

        # Recent errors from g01 must now be tracked in storage
        store = app.config["STORAGE"]
        assert store.get_recent_error_tags()


@pytest.mark.integration
class TestSQLitePersistenceAcrossRestarts:
    def test_state_persists_across_independent_app_instances(self, tmp_path):
        db_file = tmp_path / "persistent.db"

        # Instance 1: complete diagnostic, master g01, toggle vocab, save OpenRouter settings, log AI error
        app1 = create_app(db_path=db_file)
        app1.config["TESTING"] = True

        def mock_handler(request):
            body = json.loads(request.content.decode("utf-8"))
            prompt = body["messages"][0]["content"]
            if "generate exactly" in prompt.lower():
                qs = [
                    {
                        "id": f"q{i}",
                        "type": "fill_blank",
                        "topic_id": "g01_pronouns_be",
                        "prompt_pt": "Complete:",
                        "sentence": "She ___ ready.",
                        "full_sentence": "She is ready.",
                        "expected_answer": "is",
                        "grammar_tags": ["to_be", "he_she_it"],
                        "explanation_pt": "Use is com she.",
                    }
                    for i in range(1, 11)
                ]
                return httpx.Response(
                    200, json={"choices": [{"message": {"content": json.dumps({"questions": qs})}}]}
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "is_correct": False,
                                        "explanation_pt": "Use is.",
                                        "corrected_answer": "She is ready.",
                                        "b2_rewrite": "She is fully prepared.",
                                        "error_tag": "to_be",
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        app1.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(mock_handler),
        )

        c1 = app1.test_client()
        c1.post(
            "/api/diagnostic/submit",
            json={"answers": {"d1": "works", "d2": "She always goes to work.", "d3": "have lived", "d4": "x", "d5": "x"}},
        )
        c1.post("/api/vocabulary/toggle", json={"lemma": "daily", "status": "unknown"})
        c1.post(
            "/api/settings",
            json={
                "ai_provider": "openrouter",
                "ai_model": "openai/gpt-4o-mini",
                "api_key": "sk-or-v1-persist-key",
                "ai_enabled": True,
            },
        )
        start_ai = c1.post("/api/ai-practice/start", json={}).get_json()
        sid = start_ai["session_id"]
        c1.post(f"/api/ai-practice/{sid}/answer", json={"question_id": start_ai["questions"][0]["id"], "answer": "am"})
        c1.post(f"/api/ai-practice/{sid}/complete")

        # Instance 2: brand new Flask app + Storage reading the same SQLite file
        app2 = create_app(db_path=db_file)
        app2.config["TESTING"] = True
        c2 = app2.test_client()

        state = c2.get("/api/state").get_json()
        assert state["profile"]["diagnostic_completed"] is True
        assert state["profile"]["cefr_level"] == "A2+"
        assert state["profile"]["streak_days"] >= 1
        assert state["mastered_topics_count"] == 1
        assert state["settings"]["ai_provider"] == "openrouter"
        assert state["settings"]["ai_model"] == "openai/gpt-4o-mini"
        assert state["settings"]["has_api_key"] is True
        assert "sk-or-v1-persist-key" not in json.dumps(state)

        daily = c2.get("/api/vocabulary?q=daily").get_json()["items"]
        assert daily[0]["status"] == "unknown"

        srs_cards = app2.config["STORAGE"].get_all_srs_cards()
        assert any(c.item_type == "error" for c in srs_cards)


@pytest.mark.integration
class TestDynamicIPlus1RecalibrationAndReset:
    def test_toggling_word_immediately_updates_lesson_example_tokens(self, tmp_path):
        app = create_app(db_path=tmp_path / "recal.db")
        app.config["TESTING"] = True
        client = app.test_client()

        # Baseline in g01: "They are ready for the exam." has all words known initially
        l1 = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        ready_sent_before = next(e for e in l1["examples"] if "ready" in e["text"])
        assert ready_sent_before["status"] == "review"

        # Toggle 'ready' to unknown
        client.post("/api/vocabulary/toggle", json={"lemma": "ready", "status": "unknown"})

        l2 = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        ready_sent_after = next(e for e in l2["examples"] if "ready" in e["text"])
        assert ready_sent_after["status"] == "i_plus_1"
        assert ready_sent_after["new_word"] == "ready"
        ready_tok = next(t for t in ready_sent_after["tokens"] if t["lemma"] == "ready")
        assert ready_tok["is_i_plus_1"] is True

        # Restore 'ready' to known
        client.post("/api/vocabulary/toggle", json={"lemma": "ready", "status": "known"})
        assert client.post("/api/analyze-sentence", json={"sentence": "They are ready."}).get_json()["status"] == "review"

    def test_export_and_reset_cycle_restores_clean_initial_state(self, tmp_path):
        app = create_app(db_path=tmp_path / "reset.db")
        app.config["TESTING"] = True
        client = app.test_client()

        client.post(
            "/api/settings",
            json={"ai_provider": "openrouter", "api_key": "sk-or-v1-do-not-export", "ai_enabled": True},
        )
        _complete_lesson(client, "g01_pronouns_be", G01_CORRECT)

        exported = client.get("/api/export").get_json()
        assert "g01_pronouns_be" in exported["topics"]
        assert "sk-or-v1-do-not-export" not in json.dumps(exported)

        res = client.post("/api/reset")
        assert res.status_code == 200

        state = client.get("/api/state").get_json()
        assert state["profile"]["diagnostic_completed"] is False
        assert state["mastered_topics_count"] == 0
        assert state["due_reviews_count"] == 0
        assert app.config["STORAGE"].get_all_srs_cards() == []
        punctual = client.get("/api/vocabulary?q=punctual").get_json()["items"]
        assert punctual[0]["status"] == "unknown"

        # Restore exported backup and verify full state comes back while API key stays intact
        imp = client.post("/api/import", json=exported)
        assert imp.status_code == 200
        assert imp.get_json()["summary"]["topics_imported"] >= 1
        restored = client.get("/api/state").get_json()
        assert restored["mastered_topics_count"] == 1
        assert client.get("/api/settings/key?provider=openrouter").get_json()["api_key"] == "sk-or-v1-do-not-export"
        punctual_after = client.get("/api/vocabulary?q=punctual").get_json()["items"]
        assert punctual_after[0]["status"] == "known"
