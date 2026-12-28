"""Tests for dual API keys (OpenRouter + Gemini), primary/secondary priority, and automatic failover."""

import json
import sqlite3

import httpx
import pytest

from tutor.ai_client import AIClient
from tutor.storage import Storage
from tutor.web import create_app


VALID_BATCH = [
    {
        "id": f"q{i}",
        "type": "fill_blank",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Complete com am, is ou are:",
        "sentence": "She ___ ready for class.",
        "full_sentence": "She is ready for class.",
        "expected_answer": "is",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Use 'is' com 'she'.",
    }
    for i in range(1, 11)
]


class TestDualKeyStorage:
    def test_saves_both_providers_independently_and_masks_publicly(self, tmp_path):
        store = Storage(tmp_path / "dual.db")
        store.set_settings(
            openrouter_api_key="sk-or-v1-primary-secret",
            openrouter_model="openai/gpt-4o-mini",
            gemini_direct_api_key="AIzaSecondarySecret",
            gemini_model="gemini-2.5-flash-lite",
            primary_provider="openrouter",
            secondary_provider="gemini",
            ai_enabled=True,
        )

        raw = store.get_settings_internal()
        assert raw["openrouter_api_key"] == "sk-or-v1-primary-secret"
        assert raw["openrouter_model"] == "openai/gpt-4o-mini"
        assert raw["gemini_direct_api_key"] == "AIzaSecondarySecret"
        assert raw["gemini_model"] == "gemini-2.5-flash-lite"
        assert raw["primary_provider"] == "openrouter"
        assert raw["secondary_provider"] == "gemini"
        assert raw["ai_provider"] == "openrouter"
        assert raw["api_key"] == "sk-or-v1-primary-secret"

        pub = store.get_settings_public()
        assert pub["primary_provider"] == "openrouter"
        assert pub["secondary_provider"] == "gemini"
        assert pub["providers"]["openrouter"]["has_api_key"] is True
        assert pub["providers"]["gemini"]["has_api_key"] is True
        assert pub["providers"]["openrouter"]["model"] == "openai/gpt-4o-mini"
        assert pub["providers"]["gemini"]["model"] == "gemini-2.5-flash-lite"
        assert "sk-or-v1-primary-secret" not in json.dumps(pub)
        assert "AIzaSecondarySecret" not in json.dumps(pub)
        assert "sk-or-v1-primary-secret" not in json.dumps(store.export_state())
        assert "AIzaSecondarySecret" not in json.dumps(store.export_state())

        # Switch priority -> legacy fields follow primary
        store.set_settings(primary_provider="gemini", secondary_provider="openrouter")
        raw2 = store.get_settings_internal()
        assert raw2["primary_provider"] == "gemini"
        assert raw2["secondary_provider"] == "openrouter"
        assert raw2["ai_provider"] == "gemini"
        assert raw2["api_key"] == "AIzaSecondarySecret"
        assert raw2["openrouter_api_key"] == "sk-or-v1-primary-secret"

        # Clear only OpenRouter key -> Gemini key stays intact
        store.set_settings(clear_api_key=True, clear_provider="openrouter")
        raw3 = store.get_settings_internal()
        assert not raw3["openrouter_api_key"]
        assert raw3["gemini_direct_api_key"] == "AIzaSecondarySecret"

    def test_same_secondary_as_primary_normalizes_to_none(self, tmp_path):
        store = Storage(tmp_path / "norm.db")
        store.set_settings(primary_provider="gemini", secondary_provider="gemini")
        raw = store.get_settings_internal()
        assert raw["primary_provider"] == "gemini"
        assert raw["secondary_provider"] == "none"

    def test_migrates_previous_settings_schema_to_dual_keys(self, tmp_path):
        db = tmp_path / "migrate_dual.db"
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                """
                CREATE TABLE settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    gemini_api_key TEXT,
                    ai_provider TEXT NOT NULL DEFAULT 'openrouter',
                    ai_model TEXT NOT NULL DEFAULT 'google/gemini-2.0-flash-001',
                    api_key TEXT,
                    ai_enabled INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                "INSERT INTO settings (id, gemini_api_key, ai_provider, ai_model, api_key, ai_enabled) "
                "VALUES (1, 'sk-or-v1-old', 'openrouter', 'openai/gpt-4o-mini', 'sk-or-v1-old', 1)"
            )
            conn.commit()

        store = Storage(db)
        raw = store.get_settings_internal()
        assert raw["openrouter_api_key"] == "sk-or-v1-old"
        assert raw["openrouter_model"] == "openai/gpt-4o-mini"
        assert raw["primary_provider"] == "openrouter"
        assert raw["secondary_provider"] == "gemini"
        assert raw["ai_enabled"] is True


class TestFailoverAIClient:
    def test_primary_success_never_calls_secondary(self):
        from tutor.ai_client import FailoverAIClient

        calls = {"primary": 0, "secondary": 0}

        def p_handler(req):
            calls["primary"] += 1
            body = {"sentence": "She reads a reliable book.", "pt_translation": "Ela le um livro confiavel."}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})

        def s_handler(req):
            calls["secondary"] += 1
            return httpx.Response(200, json={})

        primary = AIClient(api_key="sk-or-1", provider="openrouter", transport=httpx.MockTransport(p_handler))
        secondary = AIClient(api_key="AIza-2", provider="gemini", transport=httpx.MockTransport(s_handler))
        client = FailoverAIClient(primary, secondary)

        extra = client.generate_extra_i1(
            topic_title="Present Simple",
            known_words={"she", "read", "a", "book"},
            target_word="reliable",
            fallback_sentence="Fallback.",
        )
        assert extra["source"] == "openrouter"
        assert extra["failover_used"] is False
        assert calls == {"primary": 1, "secondary": 0}

    @pytest.mark.parametrize("status_code", [429, 402])
    def test_openrouter_limit_fails_over_to_gemini_across_all_methods(self, status_code):
        from tutor.ai_client import FailoverAIClient

        def p_handler(req):
            return httpx.Response(status_code, json={"error": {"message": "Limit reached"}})

        def s_handler(req):
            raw = json.loads(req.content.decode("utf-8"))
            prompt = raw["contents"][0]["parts"][0]["text"]
            if "generate exactly" in prompt.lower():
                out = {"questions": VALID_BATCH}
            elif "b2_rewrite" in prompt and "error_tag" in prompt:
                out = {
                    "is_correct": True,
                    "explanation_pt": "Correto.",
                    "corrected_answer": "She is ready.",
                    "b2_rewrite": "She is prepared.",
                    "error_tag": "to_be",
                }
            elif "b2_rewrite" in prompt:
                out = {
                    "grammar_spelling": "Sem erros.",
                    "naturalness_vocab": "Claro.",
                    "b2_rewrite": "She reads consistently.",
                }
            else:
                out = {"sentence": "She reads a reliable book.", "pt_translation": "Ela le."}
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]})

        primary = AIClient(api_key="sk-or-1", provider="openrouter", transport=httpx.MockTransport(p_handler))
        secondary = AIClient(api_key="AIza-2", provider="gemini", transport=httpx.MockTransport(s_handler))
        client = FailoverAIClient(primary, secondary)

        extra = client.generate_extra_i1("Topic", {"she", "read", "a", "book"}, "reliable", "Fallback.")
        assert extra["source"] == "gemini"
        assert extra["failover_used"] is True
        assert str(status_code) in extra["failover_reason"]

        wf = client.evaluate_writing("Prompt", "She reads.", "A2")
        assert wf is not None and wf["b2_rewrite"] == "She reads consistently."
        assert client.used_failover is True
        assert client.last_used_provider == "gemini"

        qs = client.generate_practice_questions(10, [{"id": "g01", "title": "Be"}], {"she", "be", "ready"}, [], [], [], ["fill_blank"])
        assert qs is not None and len(qs) == 10
        assert client.used_failover is True

        graded = client.grade_practice_answer(VALID_BATCH[0], "is", "A2")
        assert graded is not None and graded["is_correct"] is True
        assert client.used_failover is True

    def test_gemini_429_fails_over_to_openrouter(self):
        from tutor.ai_client import FailoverAIClient

        primary = AIClient(
            api_key="AIza-1",
            provider="gemini",
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "Quota"}})),
        )
        secondary = AIClient(
            api_key="sk-or-2",
            provider="openrouter",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {"sentence": "She reads a reliable book.", "pt_translation": "Ela le."}
                                    )
                                }
                            }
                        ]
                    },
                )
            ),
        )
        client = FailoverAIClient(primary, secondary)
        extra = client.generate_extra_i1("Topic", {"she", "read", "a", "book"}, "reliable", "Fallback.")
        assert extra["source"] == "openrouter"
        assert extra["failover_used"] is True

    def test_both_fail_returns_local_fallback_safely(self):
        from tutor.ai_client import FailoverAIClient

        primary = AIClient(
            api_key="sk-or-1",
            provider="openrouter",
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={})),
        )
        secondary = AIClient(
            api_key="AIza-2",
            provider="gemini",
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={})),
        )
        client = FailoverAIClient(primary, secondary)
        extra = client.generate_extra_i1("Topic", {"she", "read", "a", "book"}, "reliable", "She reads a book.")
        assert extra["source"] == "local_fallback"

    def test_i_plus_1_rejection_on_primary_does_not_trigger_secondary(self):
        from tutor.ai_client import FailoverAIClient

        sec_called = {"n": 0}
        primary = AIClient(
            api_key="sk-or-1",
            provider="openrouter",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "sentence": "She meticulously scrutinized unprecedented hypotheses.",
                                            "pt_translation": "Dificil.",
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )
            ),
        )

        def sec_handler(req):
            sec_called["n"] += 1
            return httpx.Response(200, json={})

        secondary = AIClient(api_key="AIza-2", provider="gemini", transport=httpx.MockTransport(sec_handler))
        client = FailoverAIClient(primary, secondary)
        extra = client.generate_extra_i1("Topic", {"she", "read", "a", "book"}, "reliable", "She reads a book.")
        assert extra["source"] == "local_fallback_rejected_ai"
        assert sec_called["n"] == 0


class TestFailoverAPIContract:
    def test_dual_key_endpoints_and_automatic_failover_in_ai_practice(self, tmp_path):
        app = create_app(db_path=tmp_path / "failover_api.db")
        app.config["TESTING"] = True

        def factory(cfg):
            if cfg["ai_provider"] == "openrouter":
                return AIClient(
                    api_key=cfg["api_key"],
                    provider="openrouter",
                    model=cfg["ai_model"],
                    transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "Rate limit"}})),
                )
            def g_handler(req):
                raw = json.loads(req.content.decode("utf-8"))
                prompt = raw["contents"][0]["parts"][0]["text"]
                if "generate exactly" in prompt.lower():
                    out = {"questions": VALID_BATCH}
                else:
                    out = {
                        "is_correct": True,
                        "explanation_pt": "Correto via Gemini.",
                        "corrected_answer": "is",
                        "b2_rewrite": "She is prepared for class.",
                        "error_tag": "to_be",
                    }
                return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]})

            return AIClient(
                api_key=cfg["api_key"],
                provider="gemini",
                model=cfg["ai_model"],
                transport=httpx.MockTransport(g_handler),
            )

        app.config["AI_CLIENT_FACTORY"] = factory
        client = app.test_client()

        # Save BOTH keys with OpenRouter primary and Gemini secondary
        save = client.post(
            "/api/settings",
            json={
                "openrouter_api_key": "sk-or-v1-main",
                "openrouter_model": "openai/gpt-4o-mini",
                "gemini_direct_api_key": "AIza-backup",
                "gemini_model": "gemini-2.5-flash",
                "primary_provider": "openrouter",
                "secondary_provider": "gemini",
                "ai_enabled": True,
            },
        )
        assert save.status_code == 200
        pub = save.get_json()
        assert pub["primary_provider"] == "openrouter"
        assert pub["secondary_provider"] == "gemini"
        assert pub["providers"]["openrouter"]["has_api_key"] is True
        assert pub["providers"]["gemini"]["has_api_key"] is True

        # Fetch each saved key individually with no-store
        k_or = client.get("/api/settings/key?provider=openrouter")
        assert k_or.headers.get("Cache-Control") == "no-store"
        assert k_or.get_json()["api_key"] == "sk-or-v1-main"
        k_gem = client.get("/api/settings/key?provider=gemini")
        assert k_gem.get_json()["api_key"] == "AIza-backup"

        # Start 10-question practice -> OpenRouter hits 429, Gemini answers automatically!
        start = client.post("/api/ai-practice/start", json={})
        assert start.status_code == 200
        sdata = start.get_json()
        assert sdata["meta"]["provider"] == "gemini"
        assert sdata["meta"]["failover_used"] is True
        assert len(sdata["questions"]) == 10

        ans = client.post(
            f"/api/ai-practice/{sdata['session_id']}/answer",
            json={"question_id": sdata["questions"][0]["id"], "answer": "is"},
        )
        assert ans.status_code == 200
        adata = ans.get_json()
        assert adata["source"] == "gemini"
        assert adata["failover_used"] is True
