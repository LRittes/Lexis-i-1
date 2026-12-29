"""HTTP API and UI shell contract tests for Lexis i+1."""

import json

from tutor.web import create_app


def _client(tmp_path):
    app = create_app(db_path=tmp_path / "api.db")
    app.config["TESTING"] = True
    return app.test_client()


class TestUIAndInitialState:
    def test_root_serves_spa_shell_with_assets(self, tmp_path):
        client = _client(tmp_path)
        res = client.get("/")
        assert res.status_code == 200
        html = res.get_data(as_text=True)
        assert "Lexis i+1" in html
        assert "/static/styles.css" in html
        assert "/static/app.js" in html
        assert 'id="error-modal-backdrop"' in html
        assert 'id="error-modal"' in html
        assert 'id="error-modal-body"' in html
        assert 'id="error-modal-copy"' in html

    def test_root_versioned_static_assets_prevent_stale_cache(self, tmp_path):
        import re

        client = _client(tmp_path)
        res = client.get("/")
        assert res.status_code == 200
        assert res.headers.get("Cache-Control") == "no-store"
        html = res.get_data(as_text=True)
        assert re.search(r"/static/styles\.css\?v=\d+", html)
        assert re.search(r"/static/app\.js\?v=\d+", html)
        css = client.get("/static/styles.css")
        assert css.status_code == 200
        assert "animation: spin 3s linear infinite;" in css.get_data(as_text=True)

    def test_initial_state_requires_diagnostic(self, tmp_path):
        client = _client(tmp_path)
        res = client.get("/api/state")
        assert res.status_code == 200
        data = res.get_json()
        assert data["profile"]["diagnostic_completed"] is False
        assert data["vocab_counts"]["known"] >= 300
        assert data["due_reviews_count"] == 0
        assert data["next_topic_id"] == "g01_pronouns_be"


class TestDiagnosticFlow:
    def test_get_diagnostic_hides_answers(self, tmp_path):
        client = _client(tmp_path)
        res = client.get("/api/diagnostic")
        assert res.status_code == 200
        items = res.get_json()["questions"]
        assert len(items) == 5
        for q in items:
            assert "expected" not in q
            assert "answer" not in q
            assert "accepted_answers" not in q

    def test_submit_diagnostic_calibrates_level_and_unlocks_start(self, tmp_path):
        client = _client(tmp_path)
        res = client.post(
            "/api/diagnostic/submit",
            json={
                "answers": {
                    "d1": "works",
                    "d2": "She always goes to work.",
                    "d3": "have lived",
                    "d4": "wrong",
                    "d5": "necesary",
                }
            },
        )
        assert res.status_code == 200
        data = res.get_json()
        assert data["score"] == 3
        assert data["cefr_level"] == "A2+"
        assert len(data["feedback"]) == 5
        assert all(f["explanation_pt"] for f in data["feedback"])

        state = client.get("/api/state").get_json()
        assert state["profile"]["diagnostic_completed"] is True
        assert state["profile"]["cefr_level"] == "A2+"


class TestLessonLifecycleAndMasteryGate:
    def test_lessons_endpoint_returns_phase1_and_phase2_preview(self, tmp_path):
        client = _client(tmp_path)
        res = client.get("/api/lessons")
        assert res.status_code == 200
        data = res.get_json()
        assert len(data["phase_1"]) == 15
        assert len(data["phase_2_preview"]) == 4
        assert data["phase_1"][0]["status"] == "unlocked"

    def test_start_answer_hint_remedial_and_complete_failure_then_mastery(self, tmp_path):
        client = _client(tmp_path)
        start = client.post("/api/lessons/g01_pronouns_be/start")
        assert start.status_code == 200
        payload = start.get_json()
        sid = payload["session_id"]
        assert payload["topic"]["id"] == "g01_pronouns_be"
        assert len(payload["examples"]) >= 2
        assert "tokens" in payload["examples"][0]
        exercises = payload["exercises"]
        assert len(exercises) >= 4
        for ex in exercises:
            assert "expected_answer" not in ex
            assert "accepted_answers" not in ex

        # Trigger hint on first exercise -> disqualifies unassisted credit
        hint_res = client.post(f"/api/sessions/{sid}/hint", json={"exercise_id": exercises[0]["id"]})
        assert hint_res.status_code == 200
        assert hint_res.get_json()["hint"]

        # Map correct answers for g01
        correct_map = {
            "g01_e1": "is",
            "g01_e2": "is",
            "g01_e3": "Is she in the library?",
            "g01_e4": "They are ready for the class.",
        }

        # First session: answer 1 with hint, 2 wrong (trigger remedial), 1 right -> < 80% unassisted
        ans1 = client.post(
            f"/api/sessions/{sid}/answer",
            json={"exercise_id": exercises[0]["id"], "answer": correct_map[exercises[0]["id"]]},
        ).get_json()
        assert ans1["is_correct"] is True
        assert ans1["used_hint"] is True

        ans2 = client.post(
            f"/api/sessions/{sid}/answer",
            json={"exercise_id": exercises[1]["id"], "answer": "wrong"},
        ).get_json()
        assert ans2["is_correct"] is False
        assert ans2["correct_answer"]

        ans3 = client.post(
            f"/api/sessions/{sid}/answer",
            json={"exercise_id": exercises[2]["id"], "answer": "wrong order"},
        ).get_json()
        assert ans3["is_correct"] is False
        assert ans3["remedial_exercise"] is not None
        assert ans3["remedial_exercise"]["remedial"] is True

        ans4 = client.post(
            f"/api/sessions/{sid}/answer",
            json={"exercise_id": exercises[3]["id"], "answer": correct_map[exercises[3]["id"]]},
        ).get_json()
        assert ans4["is_correct"] is True

        comp = client.post(f"/api/sessions/{sid}/complete").get_json()
        assert comp["mastered"] is False
        assert comp["score"] < 0.8

        # Second session: answer all 4 without hints -> 100% mastered!
        start2 = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        sid2 = start2["session_id"]
        for ex in start2["exercises"]:
            res_a = client.post(
                f"/api/sessions/{sid2}/answer",
                json={"exercise_id": ex["id"], "answer": correct_map[ex["id"]]},
            ).get_json()
            assert res_a["is_correct"] is True

        comp2 = client.post(f"/api/sessions/{sid2}/complete").get_json()
        assert comp2["mastered"] is True
        assert comp2["score"] == 1.0
        assert "g02_present_simple_3rd" in comp2["unlocked_topics"]

        # New vocab "punctual" promoted to known and SRS card created
        known_check = client.get("/api/vocabulary?q=punctual").get_json()["items"]
        assert known_check[0]["status"] == "known"
        assert len(client.get("/api/reviews/due").get_json()["cards"]) == 0  # scheduled for +1 day

        # Start g02 and confirm cumulative recycling tag 'he_she_it' is reported
        g02 = client.post("/api/lessons/g02_present_simple_3rd/start").get_json()
        assert isinstance(g02["recycled_concepts"], list)
        # Every lesson exercise exposes both Easy/Hard prompts and fill_blank exposes base_word
        for ex in g02["exercises"]:
            assert "prompt_hard" in ex
            assert "prompt_hard_pt" in ex
            assert "base_word" in ex
        g02_fb = [ex for ex in g02["exercises"] if ex["type"] == "fill_blank"]
        assert g02_fb and g02_fb[0]["base_word"]
        assert g02_fb[0]["prompt_hard_pt"] == "Complete a lacuna:"
        assert g02_fb[0]["base_word"].lower() not in g02_fb[0]["prompt_hard_pt"].lower()


class TestVocabularyAnalyzeAndReviews:
    def test_toggle_vocabulary_recalibrates_analyze_sentence_live(self, tmp_path):
        client = _client(tmp_path)
        a1 = client.post("/api/analyze-sentence", json={"sentence": "She studies daily."}).get_json()
        assert a1["status"] == "review"

        tog = client.post("/api/vocabulary/toggle", json={"lemma": "daily", "status": "unknown"})
        assert tog.status_code == 200
        assert tog.get_json()["status"] == "unknown"

        a2 = client.post("/api/analyze-sentence", json={"sentence": "She studies daily."}).get_json()
        assert a2["status"] == "i_plus_1"
        assert a2["new_word"] == "daily"

        listed = client.get("/api/vocabulary?status=unknown").get_json()["items"]
        assert any(i["lemma"] == "daily" for i in listed)

    def test_vocabulary_endpoint_supports_sorting_and_safe_fallback(self, tmp_path):
        client = _client(tmp_path)
        asc_words = [i["lemma"] for i in client.get("/api/vocabulary?sort_by=lemma&sort_dir=asc").get_json()["items"]]
        desc_words = [i["lemma"] for i in client.get("/api/vocabulary?sort_by=lemma&sort_dir=desc").get_json()["items"]]
        assert asc_words == sorted(asc_words, key=str.lower)
        assert desc_words == sorted(desc_words, key=str.lower, reverse=True)

        asc_pt = [i["pt_meaning"] for i in client.get("/api/vocabulary?sort_by=pt_meaning&sort_dir=asc").get_json()["items"]]
        desc_pt = [i["pt_meaning"] for i in client.get("/api/vocabulary?sort_by=pt_meaning&sort_dir=desc").get_json()["items"]]
        assert asc_pt == sorted(asc_pt, key=str.lower)
        assert desc_pt == sorted(desc_pt, key=str.lower, reverse=True)

        rank = {"A1": 10, "A2-": 19, "A2": 20, "A2+": 21, "B1-": 29, "B1": 30, "B1+": 31, "B2-": 39, "B2": 40, "B2+": 41, "C1": 50, "C2": 60}
        asc_cefr = [rank.get(i["cefr"].upper(), 99) for i in client.get("/api/vocabulary?sort_by=cefr&sort_dir=asc").get_json()["items"]]
        desc_cefr = [rank.get(i["cefr"].upper(), 99) for i in client.get("/api/vocabulary?sort_by=cefr&sort_dir=desc").get_json()["items"]]
        assert asc_cefr == sorted(asc_cefr)
        assert desc_cefr == sorted(desc_cefr, reverse=True)

        # Invalid parameters fall back safely to lemma asc
        fallback = [i["lemma"] for i in client.get("/api/vocabulary?sort_by=DROP_TABLE&sort_dir=SIDEWAYS").get_json()["items"]]
        assert fallback == asc_words

    def test_extra_i1_endpoint_guarantees_valid_i_plus_1(self, tmp_path):
        client = _client(tmp_path)
        res = client.post("/api/lessons/g01_pronouns_be/extra-i1")
        assert res.status_code == 200
        data = res.get_json()
        assert data["analysis"]["unknown_count"] <= 1
        assert data["sentence"]

    def test_review_cycle_answers_due_card(self, tmp_path):
        app = create_app(db_path=tmp_path / "rev.db")
        app.config["TESTING"] = True
        store = app.config["STORAGE"]
        from datetime import datetime, timedelta, timezone
        from tutor.models import SRSCard

        store.upsert_srs_card(
            SRSCard(
                item_key="vocab:punctual",
                item_type="vocab",
                prompt="punctual",
                answer="pontual",
                interval_days=1,
                ease_factor=2.5,
                repetitions=1,
                lapses=0,
                due_at=(datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
                context_sentence="He is punctual every morning.",
            )
        )
        client = app.test_client()
        due = client.get("/api/reviews/due").get_json()["cards"]
        assert len(due) == 1
        ans = client.post(
            "/api/reviews/answer",
            json={"item_key": "vocab:punctual", "is_correct": True},
        )
        assert ans.status_code == 200
        assert ans.get_json()["card"]["interval_days"] == 3
        assert len(client.get("/api/reviews/due").get_json()["cards"]) == 0


class TestSettingsAndExport:
    def test_settings_never_leak_api_key_and_export_works(self, tmp_path):
        client = _client(tmp_path)
        post = client.post(
            "/api/settings",
            json={"gemini_api_key": "AIzaSecretTestValue999", "ai_enabled": True},
        )
        assert post.status_code == 200
        got = client.get("/api/settings").get_json()
        assert got["has_api_key"] is True
        assert got["ai_enabled"] is True
        assert "AIzaSecretTestValue999" not in json.dumps(got)

        exp = client.get("/api/export").get_json()
        assert "profile" in exp
        assert "vocabulary" in exp
        assert "AIzaSecretTestValue999" not in json.dumps(exp)

    def test_settings_supports_openrouter_provider_and_model_without_leaking_key(self, tmp_path):
        client = _client(tmp_path)
        post = client.post(
            "/api/settings",
            json={
                "ai_provider": "openrouter",
                "ai_model": "openai/gpt-4o-mini",
                "api_key": "sk-or-v1-secret-test",
                "ai_enabled": True,
            },
        )
        assert post.status_code == 200
        got = client.get("/api/settings").get_json()
        assert got["ai_provider"] == "openrouter"
        assert got["ai_model"] == "openai/gpt-4o-mini"
        assert got["has_api_key"] is True
        assert got["ai_enabled"] is True
        assert "sk-or-v1-secret-test" not in json.dumps(got)

        exp = client.get("/api/export").get_json()
        assert exp["settings"]["ai_provider"] == "openrouter"
        assert exp["settings"]["ai_model"] == "openai/gpt-4o-mini"
        assert "sk-or-v1-secret-test" not in json.dumps(exp)

    def test_settings_test_endpoint_checks_unsaved_key_without_persisting(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient

        app = create_app(db_path=tmp_path / "test_key.db")
        app.config["TESTING"] = True
        captured = {}

        def factory(cfg):
            captured["cfg"] = cfg
            return AIClient(
                api_key=cfg["api_key"],
                provider=cfg["ai_provider"],
                model=cfg["ai_model"],
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
                ),
            )

        app.config["AI_CLIENT_FACTORY"] = factory
        client = app.test_client()

        # Without key in body or DB -> 400
        empty = client.post("/api/settings/test", json={"ai_provider": "openrouter"})
        assert empty.status_code == 400
        assert empty.get_json()["valid"] is False

        # Test unsaved key -> 200 valid, NOT persisted in DB, never leaked
        secret = "sk-or-v1-unsaved-key-999"
        res = client.post(
            "/api/settings/test",
            json={
                "ai_provider": "openrouter",
                "ai_model": "openai/gpt-4o-mini",
                "api_key": secret,
            },
        )
        assert res.status_code == 200
        body = res.get_json()
        assert body["valid"] is True
        assert body["provider"] == "openrouter"
        assert body["model"] == "openai/gpt-4o-mini"
        assert secret not in json.dumps(body)

        # DB must still have no saved key
        got = client.get("/api/settings").get_json()
        assert got["has_api_key"] is False

        # Once saved, empty api_key tests the saved key
        client.post(
            "/api/settings",
            json={"ai_provider": "openrouter", "ai_model": "openai/gpt-4o-mini", "api_key": "sk-or-v1-saved"},
        )
        saved_check = client.post("/api/settings/test", json={"ai_provider": "openrouter"})
        assert saved_check.status_code == 200
        assert saved_check.get_json()["valid"] is True
        assert captured["cfg"]["api_key"] == "sk-or-v1-saved"

    def test_settings_test_isolates_provider_key_and_model_between_tabs(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient, DEFAULT_GEMINI_MODEL

        app = create_app(db_path=tmp_path / "isolation.db")
        app.config["TESTING"] = True
        captured = {}

        def factory(cfg):
            captured["cfg"] = cfg
            return AIClient(
                api_key=cfg["api_key"],
                provider=cfg["ai_provider"],
                model=cfg["ai_model"],
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        200,
                        json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
                        if cfg["ai_provider"] == "gemini"
                        else {"choices": [{"message": {"content": "ok"}}]},
                    )
                ),
            )

        app.config["AI_CLIENT_FACTORY"] = factory
        client = app.test_client()

        # 1. Save OpenRouter with a custom model 'vendor/yyy'
        client.post(
            "/api/settings",
            json={
                "ai_provider": "openrouter",
                "ai_model": "vendor/yyy",
                "api_key": "sk-or-v1-saved",
                "ai_enabled": True,
            },
        )

        # 2. Testing Gemini WITHOUT sending a Gemini key MUST NOT reuse OpenRouter key/model
        no_gem_key = client.post("/api/settings/test", json={"ai_provider": "gemini"})
        assert no_gem_key.status_code == 400
        assert no_gem_key.get_json()["valid"] is False
        assert "gemini" in no_gem_key.get_json()["message"].lower()

        # 3. Testing Gemini WITH a Gemini key MUST use default Gemini model, never 'vendor/yyy'
        gem_check = client.post(
            "/api/settings/test",
            json={"ai_provider": "gemini", "api_key": "AIza-direct-test"},
        )
        assert gem_check.status_code == 200
        body = gem_check.get_json()
        assert body["valid"] is True
        assert body["provider"] == "gemini"
        assert body["model"] == DEFAULT_GEMINI_MODEL
        assert "yyy" not in json.dumps(body)
        assert captured["cfg"]["ai_model"] == DEFAULT_GEMINI_MODEL
        assert captured["cfg"]["api_key"] == "AIza-direct-test"

    def test_settings_test_returns_full_untruncated_error_detail_without_leaking_key(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient

        app = create_app(db_path=tmp_path / "long_err.db")
        app.config["TESTING"] = True
        secret = "sk-or-v1-secret-long-err"
        tail_marker = "COMPLETE_ERROR_TAIL_XYZ_987"
        upstream_msg = (
            f"Rate limit exceeded for token {secret}. "
            + ("Please review your usage tier, organization limits, and retry-after header for more information. " * 5)
            + tail_marker
        )
        assert len(upstream_msg) > 300

        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(
                lambda req: httpx.Response(429, json={"error": {"message": upstream_msg}})
            ),
        )
        client = app.test_client()
        res = client.post(
            "/api/settings/test",
            json={"ai_provider": "openrouter", "ai_model": "openai/gpt-4o-mini", "api_key": secret},
        )
        assert res.status_code == 200
        body = res.get_json()
        assert body["valid"] is False
        assert body["status_code"] == 429
        assert tail_marker in body["detail"]
        assert tail_marker in body["message"]
        assert secret not in json.dumps(body)

    def test_settings_key_endpoint_returns_active_key_with_no_store_while_public_stays_masked(self, tmp_path):
        client = _client(tmp_path)

        # Initially empty
        empty = client.get("/api/settings/key")
        assert empty.status_code == 200
        assert empty.headers.get("Cache-Control") == "no-store"
        assert empty.get_json() == {
            "has_api_key": False,
            "ai_provider": "openrouter",
            "api_key": "",
        }

        # After saving a key, /api/settings/key returns it for the eye toggle,
        # while /api/settings and /api/export remain strictly masked
        secret = "sk-or-v1-visible-toggle-test"
        client.post(
            "/api/settings",
            json={"ai_provider": "openrouter", "api_key": secret, "ai_enabled": True},
        )
        raw_res = client.get("/api/settings/key")
        assert raw_res.status_code == 200
        assert raw_res.headers.get("Cache-Control") == "no-store"
        assert raw_res.get_json() == {
            "has_api_key": True,
            "ai_provider": "openrouter",
            "api_key": secret,
        }
        assert secret not in json.dumps(client.get("/api/settings").get_json())
        assert secret not in json.dumps(client.get("/api/export").get_json())

        # After clearing, /api/settings/key returns empty again
        client.post("/api/settings", json={"clear_api_key": True, "ai_enabled": False})
        cleared = client.get("/api/settings/key").get_json()
        assert cleared["has_api_key"] is False
        assert cleared["api_key"] == ""

    def test_import_endpoint_validates_payload_and_preserves_keys(self, tmp_path):
        client = _client(tmp_path)
        client.post(
            "/api/settings",
            json={"openrouter_api_key": "sk-keep-me", "ai_enabled": True},
        )
        # Non-dict JSON body -> 400
        assert client.post("/api/import", json=["bad"]).status_code == 400
        # Missing recognized section -> 400
        assert client.post("/api/import", json={"foo": "bar"}).status_code == 400
        # Invalid vocabulary status -> 400
        assert client.post("/api/import", json={"vocabulary": [{"lemma": "x", "status": "bogus"}]}).status_code == 400

        # Valid backup restores profile/vocab/topics/srs without overriding saved key
        backup = {
            "profile": {"cefr_level": "B1", "diagnostic_completed": True, "diagnostic_score": 5, "streak_days": 4},
            "settings": {"openrouter_api_key": "SHOULD_BE_IGNORED"},
            "topics": {"g01_pronouns_be": {"status": "mastered", "best_score": 1.0, "attempts_count": 1}},
            "vocabulary": [{"lemma": "punctual", "pt_meaning": "pontual", "pos": "adj", "cefr": "A2", "status": "known"}],
            "srs_cards": [],
        }
        res = client.post("/api/import", json=backup)
        assert res.status_code == 200
        body = res.get_json()
        assert body["ok"] is True
        assert body["summary"]["topics_imported"] == 1
        assert client.get("/api/state").get_json()["profile"]["cefr_level"] == "B1"
        assert client.get("/api/settings/key?provider=openrouter").get_json()["api_key"] == "sk-keep-me"

    def test_recurring_errors_endpoint_enriches_labels_and_topic_links(self, tmp_path):
        client = _client(tmp_path)
        empty = client.get("/api/errors/recurring?limit=invalid")
        assert empty.status_code == 200
        assert empty.get_json() == {"total_errors": 0, "items": []}

        store = client.application.config["STORAGE"]
        sid = store.create_session("g02_present_simple_3rd", ["e1"])
        store.record_attempt(sid, "e1", "wrong", False, False, "grammar", ["he_she_it", "custom_tag"])
        store.record_attempt(sid, "e2", "wrong", False, False, "grammar", ["he_she_it"])

        res = client.get("/api/errors/recurring?limit=5")
        assert res.status_code == 200
        body = res.get_json()
        assert body["total_errors"] == 3
        assert body["items"][0]["tag"] == "he_she_it"
        assert body["items"][0]["label"] == "Concordância he/she/it"
        assert body["items"][0]["count"] == 2
        assert body["items"][0]["topic_id"] == "g01_pronouns_be"
        assert body["items"][0]["topic_unlocked"] is True
        assert body["items"][1]["label"] == "Custom tag"
        assert body["items"][1]["topic_id"] is None
        assert body["items"][1]["topic_unlocked"] is False

    def test_working_models_saved_automatically_on_valid_test_and_ai_use(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient

        def fake_factory(cfg):
            provider = cfg["ai_provider"]
            api_key = cfg["api_key"]
            model = cfg["ai_model"]

            def handler(req):
                if "chat/completions" in str(req.url):
                    return httpx.Response(
                        200,
                        json={
                            "choices": [
                                {
                                    "message": {
                                        "content": json.dumps(
                                            {"sentence": "She reads a reliable book.", "pt_translation": "Ela lê."}
                                        )
                                    }
                                }
                            ]
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {"content": {"parts": [{"text": "ok"}]}}
                        ]
                    },
                )

            return AIClient(
                api_key=api_key,
                provider=provider,
                model=model,
                transport=httpx.MockTransport(handler),
            )

        app = create_app(db_path=tmp_path / "wm.db")
        app.config["TESTING"] = True
        app.config["AI_CLIENT_FACTORY"] = fake_factory
        client = app.test_client()

        # Valid connection test saves model automatically and returns updated working_models
        test_res = client.post(
            "/api/settings/test",
            json={"ai_provider": "openrouter", "ai_model": "openai/gpt-4o-mini", "api_key": "sk-ok"},
        )
        assert test_res.status_code == 200
        body = test_res.get_json()
        assert body["valid"] is True
        assert body["working_models"]["openrouter"] == ["openai/gpt-4o-mini"]

        # Save settings and generate extra-i1 with another model -> also saved automatically
        client.post(
            "/api/settings",
            json={
                "primary_provider": "openrouter",
                "openrouter_model": "google/gemini-2.0-flash-001",
                "openrouter_api_key": "sk-ok",
                "ai_enabled": True,
            },
        )
        extra = client.post("/api/lessons/g01_pronouns_be/extra-i1")
        assert extra.status_code == 200
        assert extra.get_json()["source"] == "openrouter"
        wm = client.get("/api/settings").get_json()["working_models"]
        assert wm["openrouter"] == ["google/gemini-2.0-flash-001", "openai/gpt-4o-mini"]

    def test_lesson_sentence_order_exposes_starter_tokens_and_ai_hint_endpoint_works(self, tmp_path):
        client = _client(tmp_path)
        lesson = client.post("/api/lessons/g01_pronouns_be/start").get_json()
        order_exercises = [ex for ex in lesson["exercises"] if ex["type"] == "sentence_order"]
        assert order_exercises, "Expected at least one sentence_order exercise in g01"
        assert len(order_exercises[0]["starter_tokens"]) == 2

        store = client.application.config["STORAGE"]
        ai_sid = store.create_ai_practice_session(
            None,
            [
                {
                    "id": "aiq_1",
                    "type": "sentence_order",
                    "prompt_pt": "Ordene:",
                    "tokens": ["daily.", "reads", "She"],
                    "expected_answer": "She reads daily.",
                    "full_sentence": "She reads daily.",
                    "grammar_tags": ["word_order"],
                }
            ],
            {},
        )
        assert client.post("/api/ai-practice/missing/hint", json={"question_id": "aiq_1"}).status_code == 404
        assert client.post(f"/api/ai-practice/{ai_sid}/hint", json={"question_id": "missing"}).status_code == 404
        res = client.post(f"/api/ai-practice/{ai_sid}/hint", json={"question_id": "aiq_1"})
        assert res.status_code == 200
        data = res.get_json()
        assert data["question_id"] == "aiq_1"
        assert data["used_hint"] is True
        assert "She" in data["hint"]

    def test_easy_difficulty_records_short_srs_review_on_ai_practice_and_reviews_answer(self, tmp_path):
        client = _client(tmp_path)
        store = client.application.config["STORAGE"]
        ai_sid = store.create_ai_practice_session(
            None,
            [
                {
                    "id": "aiq_easy",
                    "type": "fill_blank",
                    "prompt_pt": "Complete:",
                    "sentence": "She ___ daily.",
                    "expected_answer": "works",
                    "full_sentence": "She works daily.",
                    "grammar_tags": ["he_she_it"],
                }
            ],
            {},
        )
        # Correct answer using EASY mode still enqueues a 1-day SRS review card
        ans = client.post(
            f"/api/ai-practice/{ai_sid}/answer",
            json={"question_id": "aiq_easy", "answer": "works", "difficulty": "easy"},
        )
        assert ans.status_code == 200
        body = ans.get_json()
        assert body["is_correct"] is True
        assert body["difficulty"] == "easy"
        assert body["added_to_srs"] is True

        # Reviewing a card with difficulty=easy uses shorter interval (7 vs 14 at rep 3 -> 4)
        from datetime import datetime, timezone
        from tutor.models import SRSCard

        due_now = datetime.now(timezone.utc).isoformat()
        store.upsert_srs_card(SRSCard("vocab:test", "vocab", "test", "teste", 7, 2.5, 3, 0, due_now))
        rev = client.post("/api/reviews/answer", json={"item_key": "vocab:test", "is_correct": True, "difficulty": "easy"})
        assert rev.status_code == 200
        assert rev.get_json()["card"]["interval_days"] == 7

    def test_used_hint_enqueues_short_srs_review_on_ai_practice_and_scales_review_interval(self, tmp_path):
        client = _client(tmp_path)
        store = client.application.config["STORAGE"]
        ai_sid = store.create_ai_practice_session(
            None,
            [
                {
                    "id": "aiq_hint_srs",
                    "type": "fill_blank",
                    "prompt_pt": "Complete:",
                    "sentence": "She ___ daily.",
                    "expected_answer": "works",
                    "full_sentence": "She works daily.",
                    "grammar_tags": ["he_she_it"],
                }
            ],
            {},
        )
        ans = client.post(
            f"/api/ai-practice/{ai_sid}/answer",
            json={"question_id": "aiq_hint_srs", "answer": "works", "difficulty": "hard", "used_hint": True},
        )
        assert ans.status_code == 200
        body = ans.get_json()
        assert body["is_correct"] is True
        assert body["used_hint"] is True
        assert body["added_to_srs"] is True

        # Both easy + used_hint on correct answer lowers initial ease factor to 2.35
        ans_both = client.post(
            f"/api/ai-practice/{ai_sid}/answer",
            json={"question_id": "aiq_hint_srs", "answer": "works", "difficulty": "easy", "used_hint": True},
        )
        assert ans_both.status_code == 200
        card = store.get_srs_card(f"error:ai:{ai_sid[:8]}:aiq_hint_srs")
        assert card.ease_factor == 2.35

        from datetime import datetime, timezone
        from tutor.models import SRSCard

        due_now = datetime.now(timezone.utc).isoformat()
        store.upsert_srs_card(SRSCard("vocab:hint", "vocab", "hint", "dica", 7, 2.5, 3, 0, due_now))
        rev = client.post(
            "/api/reviews/answer",
            json={"item_key": "vocab:hint", "is_correct": True, "difficulty": "easy", "used_hint": True},
        )
        assert rev.status_code == 200
        assert rev.get_json()["card"]["interval_days"] == 4

    def test_logs_endpoints_record_ai_failures_filter_and_clear(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient

        client = _client(tmp_path)
        app = client.application
        store = app.config["STORAGE"]

        empty = client.get("/api/logs")
        assert empty.status_code == 200
        assert empty.get_json()["counts"]["total"] == 0

        # Failing settings test logs an error
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "Rate limit hit"}})),
        )
        client.post(
            "/api/settings/test",
            json={"ai_provider": "openrouter", "ai_model": "m1", "api_key": "sk-bad"},
        )
        logs = client.get("/api/logs?level=error&limit=bad").get_json()
        assert logs["counts"]["error"] >= 1
        assert logs["items"][0]["source"] == "settings_test"
        assert "Rate limit hit" in logs["items"][0]["detail"]

        # Failing AI practice grading logs a warning
        client.post(
            "/api/settings",
            json={"primary_provider": "openrouter", "openrouter_api_key": "sk-bad", "ai_enabled": True},
        )
        ai_sid = store.create_ai_practice_session(
            None,
            [
                {
                    "id": "aiq_log",
                    "type": "fill_blank",
                    "prompt_pt": "Complete:",
                    "sentence": "She ___ daily.",
                    "expected_answer": "works",
                    "full_sentence": "She works daily.",
                    "grammar_tags": ["he_she_it"],
                }
            ],
            {},
        )
        ans = client.post(
            f"/api/ai-practice/{ai_sid}/answer",
            json={"question_id": "aiq_log", "answer": "works"},
        )
        assert ans.status_code == 200
        assert ans.get_json()["source"] == "deterministic_fallback"
        warns = client.get("/api/logs?level=warning").get_json()
        assert any(item["source"] == "ai_practice_grade" for item in warns["items"])

        # Clear logs
        cleared = client.post("/api/logs/clear")
        assert cleared.status_code == 200
        assert cleared.get_json()["ok"] is True
        assert client.get("/api/logs").get_json()["counts"]["total"] == 0

        # extra-i1 logs warning when AI configured fails, and info when failover succeeds
        store.set_settings(primary_provider="openrouter", openrouter_api_key="sk-bad", ai_enabled=True)
        extra_fail = client.post("/api/lessons/g01_pronouns_be/extra-i1")
        assert extra_fail.status_code == 200
        assert any(i["source"] == "extra_i1" for i in client.get("/api/logs?level=warning").get_json()["items"])

        store.set_settings(
            primary_provider="openrouter",
            secondary_provider="gemini",
            openrouter_api_key="sk-bad",
            gemini_direct_api_key="AIza-ok",
            ai_enabled=True,
        )

        def failover_factory(cfg):
            if cfg["ai_provider"] == "openrouter":
                return AIClient(
                    api_key=cfg["api_key"],
                    provider="openrouter",
                    model=cfg["ai_model"],
                    transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "429"}})),
                )
            return AIClient(
                api_key=cfg["api_key"],
                provider="gemini",
                model=cfg["ai_model"],
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        200,
                        json={
                            "candidates": [
                                {
                                    "content": {
                                        "parts": [
                                            {"text": json.dumps({"sentence": "She is punctual today.", "pt_translation": "Ela é pontual."})}
                                        ]
                                    }
                                }
                            ]
                        },
                    )
                ),
            )

        app.config["AI_CLIENT_FACTORY"] = failover_factory
        extra_fo = client.post("/api/lessons/g01_pronouns_be/extra-i1")
        assert extra_fo.status_code == 200
        assert extra_fo.get_json()["failover_used"] is True
        assert any(i["source"] == "failover" for i in client.get("/api/logs?level=info").get_json()["items"])

    def test_translate_pt_en_fallback_skips_srs_and_excludes_from_error_tags(self, tmp_path):
        import httpx
        from tutor.ai_client import AIClient

        client = _client(tmp_path)
        app = client.application
        store = app.config["STORAGE"]
        store.set_settings(primary_provider="openrouter", openrouter_api_key="sk-down", ai_enabled=True)
        app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
            api_key=cfg["api_key"],
            provider=cfg["ai_provider"],
            model=cfg["ai_model"],
            transport=httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "429"}})),
        )
        ai_sid = store.create_ai_practice_session(
            None,
            [
                {
                    "id": "aiq_tr",
                    "type": "translate_pt_en",
                    "prompt_pt": "Traduza para o inglês:",
                    "sentence_pt": "Nós estamos na faculdade.",
                    "expected_answer": "We are at college.",
                    "full_sentence": "We are at college.",
                    "explanation_pt": "O pronome 'We' exige 'are'.",
                    "grammar_tags": ["to_be"],
                }
            ],
            {},
        )
        res = client.post(
            f"/api/ai-practice/{ai_sid}/answer",
            json={"question_id": "aiq_tr", "answer": "We are at the university"},
        )
        assert res.status_code == 200
        body = res.get_json()
        assert body["is_correct"] is None
        assert body["needs_ai_review"] is True
        assert body["added_to_srs"] is False
        assert store.get_all_srs_cards() == []

        comp = client.post(f"/api/ai-practice/{ai_sid}/complete").get_json()
        assert comp["error_tags"] == []
        assert comp["correct_count"] == 0
