"""Tests for SQLite persistence layer."""

from datetime import datetime, timedelta, timezone

import pytest

from tutor.models import SRSCard
from tutor.storage import Storage


class TestStorageProfileAndSettings:
    def test_creates_schema_and_reads_default_profile(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        profile = store.get_profile()
        assert profile["cefr_level"] == "A2"
        assert profile["diagnostic_completed"] is False
        assert profile["streak_days"] == 0

    def test_updates_profile_and_streak(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        store.update_profile(cefr_level="A2+", diagnostic_completed=True)
        store.record_study_day(today_str="2026-12-26")
        profile = store.get_profile()
        assert profile["cefr_level"] == "A2+"
        assert profile["diagnostic_completed"] is True
        assert profile["streak_days"] == 1
        store.record_study_day(today_str="2026-12-27")
        assert store.get_profile()["streak_days"] == 2
        store.record_study_day(today_str="2026-12-27")
        assert store.get_profile()["streak_days"] == 2

    def test_settings_mask_api_key_in_public_view(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        store.set_settings(gemini_api_key="AIzaSySecretKey123456", ai_enabled=True)
        raw = store.get_settings_internal()
        assert raw["gemini_api_key"] == "AIzaSySecretKey123456"
        assert raw["ai_enabled"] is True
        pub = store.get_settings_public()
        assert pub["has_api_key"] is True
        assert "AIzaSySecretKey123456" not in str(pub)
        assert pub["ai_enabled"] is True

    def test_settings_openrouter_defaults_and_masking(self, tmp_path):
        store = Storage(tmp_path / "or.db")
        default_pub = store.get_settings_public()
        assert default_pub["ai_provider"] == "openrouter"
        assert default_pub["ai_model"] == "google/gemini-2.0-flash-001"
        assert default_pub["has_api_key"] is False

        store.set_settings(
            ai_provider="openrouter",
            ai_model="openai/gpt-4o-mini",
            api_key="sk-or-v1-secret-999",
            ai_enabled=True,
        )
        raw = store.get_settings_internal()
        assert raw["ai_provider"] == "openrouter"
        assert raw["ai_model"] == "openai/gpt-4o-mini"
        assert raw["api_key"] == "sk-or-v1-secret-999"
        pub = store.get_settings_public()
        assert pub["ai_provider"] == "openrouter"
        assert pub["ai_model"] == "openai/gpt-4o-mini"
        assert pub["has_api_key"] is True
        assert "sk-or-v1-secret-999" not in str(pub)

    def test_migrates_legacy_settings_table_preserving_key(self, tmp_path):
        import sqlite3

        db = tmp_path / "legacy.db"
        with sqlite3.connect(str(db)) as conn:
            conn.execute(
                "CREATE TABLE settings (id INTEGER PRIMARY KEY CHECK (id = 1), gemini_api_key TEXT, ai_enabled INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute("INSERT INTO settings (id, gemini_api_key, ai_enabled) VALUES (1, 'AIzaLegacyKey777', 1)")
            conn.commit()

        store = Storage(db)
        raw = store.get_settings_internal()
        assert raw["api_key"] == "AIzaLegacyKey777"
        assert raw["ai_enabled"] is True
        assert raw["ai_provider"] == "openrouter"
        assert raw["ai_model"] == "google/gemini-2.0-flash-001"


class TestStorageVocabulary:
    def test_seed_toggle_filter_and_search_vocab(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        store.seed_vocabulary(
            [
                ("she", "ela", "pronoun", "A1", "known"),
                ("work", "trabalhar", "verb", "A1", "known"),
                ("reliable", "confiavel", "adjective", "B1", "unknown"),
                ("necessary", "necessario", "adjective", "B1", "learning"),
            ]
        )
        known = store.get_known_words()
        assert known == {"she", "work"}

        unknown_list = store.list_vocabulary(status="unknown")
        assert [v["lemma"] for v in unknown_list] == ["reliable"]

        search_list = store.list_vocabulary(query="nec")
        assert [v["lemma"] for v in search_list] == ["necessary"]

        updated = store.set_word_status("reliable", "known")
        assert updated["status"] == "known"
        assert "reliable" in store.get_known_words()

    def test_list_vocabulary_sorts_by_lemma_translation_and_cefr(self, tmp_path):
        store = Storage(tmp_path / "sort.db")
        store.seed_vocabulary(
            [
                ("zebra", "animal", "noun", "B2", "known"),
                ("apple", "maca", "noun", "A1", "known"),
                ("bridge", "ponte", "noun", "A2+", "known"),
                ("cloud", "nuvem", "noun", "A2", "known"),
                ("data", "dados", "noun", "B1-", "known"),
                ("alpha", "beta", "noun", "B1", "known"),
            ]
        )

        # Default lemma A -> Z and Z -> A
        assert [v["lemma"] for v in store.list_vocabulary(sort_by="lemma", sort_dir="asc")] == [
            "alpha",
            "apple",
            "bridge",
            "cloud",
            "data",
            "zebra",
        ]
        assert [v["lemma"] for v in store.list_vocabulary(sort_by="lemma", sort_dir="desc")] == [
            "zebra",
            "data",
            "cloud",
            "bridge",
            "apple",
            "alpha",
        ]

        # Translation A -> Z and Z -> A
        assert [v["pt_meaning"] for v in store.list_vocabulary(sort_by="pt_meaning", sort_dir="asc")] == [
            "animal",
            "beta",
            "dados",
            "maca",
            "nuvem",
            "ponte",
        ]
        assert [v["pt_meaning"] for v in store.list_vocabulary(sort_by="pt_meaning", sort_dir="desc")] == [
            "ponte",
            "nuvem",
            "maca",
            "dados",
            "beta",
            "animal",
        ]

        # CEFR level order A1 < A2 < A2+ < B1- < B1 < B2 (and reversed)
        assert [v["cefr"] for v in store.list_vocabulary(sort_by="cefr", sort_dir="asc")] == [
            "A1",
            "A2",
            "A2+",
            "B1-",
            "B1",
            "B2",
        ]
        assert [v["cefr"] for v in store.list_vocabulary(sort_by="cefr", sort_dir="desc")] == [
            "B2",
            "B1",
            "B1-",
            "A2+",
            "A2",
            "A1",
        ]


class TestStorageTopicsSessionsAndSRS:
    def test_topic_progress_and_session_lifecycle(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        store.set_topic_progress("g01_pronouns_be", status="in_progress", best_score=0.6)
        prog = store.get_topic_progress_map()
        assert prog["g01_pronouns_be"]["status"] == "in_progress"
        assert prog["g01_pronouns_be"]["best_score"] == 0.6

        sid = store.create_session("g01_pronouns_be", ["ex1", "ex2"])
        store.mark_hint_used(sid, "ex1")
        store.record_attempt(
            session_id=sid,
            exercise_id="ex1",
            user_answer="is",
            is_correct=True,
            used_hint=True,
            error_type=None,
            grammar_tags=["to_be"],
        )
        store.record_attempt(
            session_id=sid,
            exercise_id="ex2",
            user_answer="am",
            is_correct=False,
            used_hint=False,
            error_type="grammar",
            grammar_tags=["to_be"],
        )
        attempts = store.get_session_attempts(sid)
        assert len(attempts) == 2
        assert attempts[0]["used_hint"] is True
        assert attempts[1]["is_correct"] is False

        store.complete_session(sid, score=0.0, mastered=False, review_items=["ex1", "ex2"])
        sess = store.get_session(sid)
        assert sess["completed"] is True
        assert sess["mastered"] is False

    def test_srs_upsert_due_and_update(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        card_due = SRSCard(
            item_key="vocab:reliable",
            item_type="vocab",
            prompt="reliable",
            answer="confiavel",
            interval_days=1,
            ease_factor=2.5,
            repetitions=1,
            lapses=0,
            due_at=(now - timedelta(hours=1)).isoformat(),
        )
        card_future = SRSCard(
            item_key="vocab:future",
            item_type="vocab",
            prompt="future",
            answer="futuro",
            interval_days=3,
            ease_factor=2.5,
            repetitions=2,
            lapses=0,
            due_at=(now + timedelta(days=2)).isoformat(),
        )
        store.upsert_srs_card(card_due)
        store.upsert_srs_card(card_future)

        due = store.get_due_srs_cards(now=now)
        assert [c.item_key for c in due] == ["vocab:reliable"]

        card_due.due_at = (now + timedelta(days=3)).isoformat()
        store.upsert_srs_card(card_due)
        assert store.get_due_srs_cards(now=now) == []

    def test_export_contains_all_user_data_without_api_key(self, tmp_path):
        store = Storage(tmp_path / "test.db")
        store.set_settings(gemini_api_key="SECRET", ai_enabled=True)
        store.seed_vocabulary([("work", "trabalhar", "verb", "A1", "known")])
        exported = store.export_state()
        assert "profile" in exported
        assert "vocabulary" in exported
        assert "topics" in exported
        assert "SECRET" not in str(exported)

    def test_import_state_restores_progress_and_preserves_api_keys(self, tmp_path):
        src = Storage(tmp_path / "src.db")
        src.update_profile(cefr_level="B1", diagnostic_completed=True, diagnostic_score=4)
        src.record_study_day(today_str="2026-12-27")
        src.record_study_day(today_str="2026-12-28")
        src.set_topic_progress("g01_pronouns_be", "mastered", 0.9, 1)
        src.seed_vocabulary([("punctual", "pontual", "adj", "A2", "known")])
        src.upsert_srs_card(
            SRSCard(
                item_key="vocab:punctual",
                item_type="vocab",
                prompt="punctual",
                answer="pontual",
                interval_days=3,
                ease_factor=2.5,
                repetitions=1,
                lapses=0,
                due_at="2026-12-30T00:00:00+00:00",
                context_sentence="He is punctual.",
            )
        )
        backup = src.export_state()

        dst = Storage(tmp_path / "dst.db")
        dst.set_settings(openrouter_api_key="KEEP_SECRET", ai_enabled=True)
        summary = dst.import_state(backup)

        assert summary == {
            "profile_updated": True,
            "topics_imported": 1,
            "vocabulary_imported": 1,
            "srs_cards_imported": 1,
        }
        assert dst.get_profile()["cefr_level"] == "B1"
        assert dst.get_profile()["streak_days"] == 2
        assert dst.get_topic_progress_map()["g01_pronouns_be"]["status"] == "mastered"
        assert dst.list_vocabulary()[0]["lemma"] == "punctual"
        assert dst.get_all_srs_cards()[0].item_key == "vocab:punctual"
        # Existing API key stays intact
        assert dst.get_settings_internal()["openrouter_api_key"] == "KEEP_SECRET"

    def test_import_state_partial_payload_and_validation_errors(self, tmp_path):
        store = Storage(tmp_path / "val.db")
        # Partial payload with only profile
        res = store.import_state({"profile": {"cefr_level": "B1", "diagnostic_completed": True}})
        assert res["profile_updated"] is True
        assert res["topics_imported"] == 0
        assert res["vocabulary_imported"] == 0
        assert res["srs_cards_imported"] == 0

        invalid_payloads = [
            "not-a-dict",
            {"settings": {}},
            {"profile": "bad"},
            {"topics": []},
            {"topics": {"g01": "bad"}},
            {"topics": {"g01": {"status": "weird"}}},
            {"vocabulary": {}},
            {"vocabulary": [{"lemma": ""}]},
            {"vocabulary": [{"lemma": "ok", "status": "weird"}]},
            {"srs_cards": {}},
            {"srs_cards": [{"item_key": ""}]},
        ]
        for bad in invalid_payloads:
            with pytest.raises(ValueError):
                store.import_state(bad)

    def test_get_recurring_errors_aggregates_lessons_and_ai_practice(self, tmp_path):
        store = Storage(tmp_path / "errs.db")
        sid = store.create_session("g02_present_simple_3rd", ["e1"])
        store.record_attempt(sid, "e1", "work", False, False, "grammar", ["he_she_it", "spelling"])
        store.record_attempt(sid, "e2", "work", False, False, "grammar", ["he_she_it"])
        store.record_attempt(sid, "e3", "works", True, False, None, ["he_she_it"])

        ai_sid = store.create_ai_practice_session(None, [], {})
        store.record_ai_practice_answer(
            ai_sid,
            "q1",
            {"is_correct": False, "error_tag": "he_she_it"},
        )
        store.record_ai_practice_answer(
            ai_sid,
            "q2",
            {"is_correct": False, "error_tag": "past_contrast"},
        )
        store.record_ai_practice_answer(
            ai_sid,
            "q3",
            {"is_correct": True, "error_tag": "spelling"},
        )

        items = store.get_recurring_errors(limit=5)
        assert items[0]["tag"] == "he_she_it"
        assert items[0]["count"] == 3
        assert items[0]["lesson_count"] == 2
        assert items[0]["ai_count"] == 1
        assert items[0]["last_seen_at"]
        assert store.get_recent_error_tags(limit=2) == ["he_she_it", "past_contrast"]

    def test_working_models_record_dedup_order_and_invalid_json_recovery(self, tmp_path):
        store = Storage(tmp_path / "models.db")
        assert store.get_working_models() == {"openrouter": [], "gemini": []}

        # Invalid provider or empty model are ignored
        assert store.record_working_model("invalid", "m1") == {"openrouter": [], "gemini": []}
        assert store.record_working_model("openrouter", "   ") == {"openrouter": [], "gemini": []}

        store.record_working_model("openrouter", "openai/gpt-4o-mini")
        store.record_working_model("openrouter", "google/gemini-2.0-flash-001")
        store.record_working_model("openrouter", "openai/gpt-4o-mini")
        store.record_working_model("gemini", "gemini-2.5-flash")

        wm = store.get_working_models()
        assert wm["openrouter"] == ["openai/gpt-4o-mini", "google/gemini-2.0-flash-001"]
        assert wm["gemini"] == ["gemini-2.5-flash"]
        assert store.get_settings_public()["working_models"] == wm

        # Corrupt JSON recovers safely to empty lists
        with store._connect() as conn:
            conn.execute("UPDATE settings SET working_models_json = 'not-json' WHERE id = 1")
            conn.commit()
        assert store.get_working_models() == {"openrouter": [], "gemini": []}

        with store._connect() as conn:
            conn.execute("UPDATE settings SET working_models_json = '[]' WHERE id = 1")
            conn.commit()
        assert store.get_working_models() == {"openrouter": [], "gemini": []}

    def test_event_logs_add_filter_prune_and_clear(self, tmp_path):
        store = Storage(tmp_path / "logs.db")
        assert store.list_logs() == []
        assert store.get_log_counts() == {"total": 0, "error": 0, "warning": 0, "info": 0}

        store.add_log("info", "failover", "Usando Gemini", "openrouter: HTTP 429", max_entries=3)
        store.add_log("warning", "ai_practice_grade", "IA indisponivel", "timeout", max_entries=3)
        store.add_log("error", "settings_test", "Falha na chave", "HTTP 401", max_entries=3)
        store.add_log("error", "ai_practice_start", "Erro ao gerar", "502", max_entries=3)

        all_logs = store.list_logs()
        assert len(all_logs) == 3  # oldest pruned cleanly
        assert all_logs[0]["source"] == "ai_practice_start"
        assert all_logs[0]["level"] == "error"

        warnings = store.list_logs(level="warning")
        assert len(warnings) == 1
        assert warnings[0]["source"] == "ai_practice_grade"

        # Invalid level falls back to unfiltered list
        assert len(store.list_logs(level="bogus")) == 3
        # Invalid level on add_log normalizes to "info"
        norm = store.add_log("weird", "src", "msg", max_entries=5)
        assert norm["level"] == "info"

        counts = store.get_log_counts()
        assert counts == {"total": 4, "error": 2, "warning": 1, "info": 1}

        deleted = store.clear_logs()
        assert deleted == 4
        assert store.list_logs() == []
