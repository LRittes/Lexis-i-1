"""End-to-end tests against a live local Flask HTTP server and a real local mock OpenRouter HTTP server."""

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from werkzeug.serving import make_server

from tutor.ai_client import AIClient
from tutor.models import SRSCard
from tutor.web import create_app


VALID_AI_BATCH = [
    {
        "id": "q1",
        "type": "fill_blank",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Complete com am, is ou are:",
        "sentence": "She ___ ready for class.",
        "full_sentence": "She is ready for class.",
        "expected_answer": "is",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Use 'is' com 'she'.",
    },
    {
        "id": "q2",
        "type": "translate_pt_en",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Traduza para o ingles:",
        "sentence_pt": "Ele esta ocupado hoje.",
        "full_sentence": "He is busy today.",
        "expected_answer": "He is busy today.",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Use 'is' com 'he'.",
    },
    {
        "id": "q3",
        "type": "error_correction",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Corrija a frase:",
        "sentence": "They is in the room.",
        "full_sentence": "They are in the room.",
        "expected_answer": "They are in the room.",
        "grammar_tags": ["to_be"],
        "explanation_pt": "Com 'they', use 'are'.",
    },
    {
        "id": "q4",
        "type": "sentence_order",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Ordene as palavras:",
        "tokens": ["home.", "at", "is", "He"],
        "full_sentence": "He is at home.",
        "expected_answer": "He is at home.",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Sujeito + verbo to be + lugar.",
    },
    {
        "id": "q5",
        "type": "complete_word",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Complete a palavra (pontual):",
        "sentence": "She is pun_____ today.",
        "prefix": "pun",
        "full_sentence": "She is punctual today.",
        "expected_answer": "punctual",
        "grammar_tags": ["spelling", "he_she_it"],
        "explanation_pt": "Grafia correta: 'punctual'.",
    },
    {
        "id": "q6",
        "type": "fill_blank",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Complete com to be:",
        "sentence": "It ___ simple now.",
        "full_sentence": "It is simple now.",
        "expected_answer": "is",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Use 'is' com 'it'.",
    },
    {
        "id": "q7",
        "type": "translate_pt_en",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Traduza para o ingles:",
        "sentence_pt": "Nos estamos prontos.",
        "full_sentence": "We are ready.",
        "expected_answer": "We are ready.",
        "grammar_tags": ["to_be"],
        "explanation_pt": "Com 'we', use 'are'.",
    },
    {
        "id": "q8",
        "type": "error_correction",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Corrija o erro:",
        "sentence": "She are calm today.",
        "full_sentence": "She is calm today.",
        "expected_answer": "She is calm today.",
        "grammar_tags": ["to_be", "he_she_it"],
        "explanation_pt": "Com 'she', use 'is'.",
    },
    {
        "id": "q9",
        "type": "sentence_order",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Ordene a frase:",
        "tokens": ["reads", "She", "daily."],
        "full_sentence": "She reads daily.",
        "expected_answer": "She reads daily.",
        "grammar_tags": ["he_she_it"],
        "explanation_pt": "Sujeito + verbo + adverbio.",
    },
    {
        "id": "q10",
        "type": "complete_word",
        "topic_id": "g01_pronouns_be",
        "prompt_pt": "Complete a palavra (seguro):",
        "sentence": "The room is s___ now.",
        "prefix": "s",
        "full_sentence": "The room is safe now.",
        "expected_answer": "safe",
        "grammar_tags": ["spelling"],
        "explanation_pt": "Grafia correta: 'safe'.",
    },
]


@pytest.fixture()
def mock_openrouter_server():
    """Real ThreadingHTTPServer simulating OpenRouter chat completions over TCP."""
    state = {"gen_calls": 0, "grade_calls": 0, "last_prompts": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            body = json.loads(raw)
            auth = self.headers.get("Authorization", "")
            model = body.get("model", "")
            prompt = body["messages"][0]["content"]
            state["last_prompts"].append(prompt)

            if auth != "Bearer sk-or-v1-live-valid":
                self._send(401, {"error": {"message": "Invalid API key"}})
                return

            if model == "vendor/does-not-exist":
                self._send(404, {"error": {"message": "Model not found"}})
                return

            if prompt == "Reply with ok.":
                self._send(200, {"choices": [{"message": {"content": "ok"}}]})
                return

            if "generate exactly" in prompt.lower():
                state["gen_calls"] += 1
                if state["gen_calls"] == 1:
                    batch = list(VALID_AI_BATCH)
                    # Inject 2 invalid (>1 unknown) items to force a real HTTP retry
                    batch[1] = {
                        "id": "q2",
                        "type": "translate_pt_en",
                        "topic_id": "g01_pronouns_be",
                        "prompt_pt": "Traduza:",
                        "sentence_pt": "Ela analisou meticulosamente a hipotese.",
                        "full_sentence": "She meticulously scrutinized unprecedented protocols.",
                        "expected_answer": "She meticulously scrutinized unprecedented protocols.",
                        "grammar_tags": ["he_she_it"],
                        "explanation_pt": "Muito dificil.",
                    }
                    batch[7] = {
                        "id": "q8",
                        "type": "error_correction",
                        "topic_id": "g01_pronouns_be",
                        "prompt_pt": "Corrija:",
                        "sentence": "He obliterate ambiguous conjectures.",
                        "full_sentence": "He obliterates ambiguous conjectures.",
                        "expected_answer": "He obliterates ambiguous conjectures.",
                        "grammar_tags": ["he_she_it"],
                        "explanation_pt": "Muito dificil.",
                    }
                    self._send(200, {"choices": [{"message": {"content": json.dumps({"questions": batch})}}]})
                else:
                    self._send(
                        200,
                        {"choices": [{"message": {"content": json.dumps({"questions": [VALID_AI_BATCH[1], VALID_AI_BATCH[7]]})}}]},
                    )
                return

            # Grading call
            state["grade_calls"] += 1
            is_wrong = "WRONG_ANSWER" in prompt
            payload = {
                "is_correct": not is_wrong,
                "explanation_pt": "Revise concordancia com terceira pessoa." if is_wrong else "Resposta correta.",
                "corrected_answer": "She is ready for class.",
                "b2_rewrite": "She is well prepared for today's lecture.",
                "error_tag": "he_she_it",
            }
            self._send(200, {"choices": [{"message": {"content": json.dumps(payload)}}]})

        def _send(self, code, data):
            raw = json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}/api/v1/chat/completions", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.fixture()
def live_app_server(tmp_path, mock_openrouter_server):
    """Real Werkzeug Flask HTTP server running on an ephemeral localhost port."""
    or_url, or_state = mock_openrouter_server
    app = create_app(db_path=tmp_path / "e2e.db")
    app.config["TESTING"] = False
    app.config["AI_CLIENT_FACTORY"] = lambda cfg: AIClient(
        api_key=cfg["api_key"],
        provider=cfg["ai_provider"],
        model=cfg["ai_model"],
        endpoint=or_url,
        timeout=10.0,
    )

    server = make_server("127.0.0.1", 0, app)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", app, or_state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.mark.e2e
class TestE2ELiveServer:
    def test_e2e_student_journey_assets_diagnostic_lessons_and_srs(self, live_app_server):
        base_url, app, _or_state = live_app_server

        with httpx.Client(base_url=base_url, timeout=10.0) as http:
            # 1. Serve HTML shell and static assets over HTTP
            html_resp = http.get("/")
            assert html_resp.status_code == 200
            html = html_resp.text
            assert 'id="app-root"' in html
            assert 'id="site-header"' in html
            assert 'id="word-popover"' in html
            assert http.get("/static/styles.css").status_code == 200
            assert http.get("/static/app.js").status_code == 200

            # 2. Diagnostic -> A2+
            diag_q = http.get("/api/diagnostic").json()["questions"]
            assert len(diag_q) == 5
            diag_sub = http.post(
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
            ).json()
            assert diag_sub["cefr_level"] == "A2+"
            assert "g01_pronouns_be" in diag_sub["mastered_topics"]

            # 3. Complete g02 -> unlock g03 -> confirm he/she/it recycling & extra i+1 example
            g02 = http.post("/api/lessons/g02_present_simple_3rd/start").json()
            sid = g02["session_id"]
            answers = {
                "g02_e1": "works",
                "g02_e2": "studies",
                "g02_e3": "She has a busy schedule today.",
                "g02_e4": "He always checks his schedule.",
            }
            for ex in g02["exercises"]:
                r = http.post(f"/api/sessions/{sid}/answer", json={"exercise_id": ex["id"], "answer": answers[ex["id"]]}).json()
                assert r["is_correct"] is True
            done = http.post(f"/api/sessions/{sid}/complete").json()
            assert done["mastered"] is True
            assert "g03_negatives_questions" in done["unlocked_topics"]

            g03 = http.post("/api/lessons/g03_negatives_questions/start").json()
            assert "he_she_it" in g03["recycled_concepts"]

            extra = http.post("/api/lessons/g03_negatives_questions/extra-i1").json()
            assert extra["analysis"]["unknown_count"] <= 1

            # 4. Real SRS review cycle (make a card due, pass it, fail another)
            store = app.config["STORAGE"]
            due_past = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
            store.upsert_srs_card(
                SRSCard("vocab:punctual", "vocab", "punctual", "pontual", 1, 2.5, 1, 0, due_past)
            )
            store.upsert_srs_card(
                SRSCard("vocab:schedule", "vocab", "schedule", "agenda", 7, 2.5, 3, 0, due_past)
            )
            due_cards = http.get("/api/reviews/due").json()["cards"]
            assert len(due_cards) == 2

            ok_rev = http.post("/api/reviews/answer", json={"item_key": "vocab:punctual", "is_correct": True}).json()
            assert ok_rev["card"]["interval_days"] == 3
            bad_rev = http.post("/api/reviews/answer", json={"item_key": "vocab:schedule", "is_correct": False}).json()
            assert bad_rev["card"]["interval_days"] == 1
            assert http.get("/api/reviews/due").json()["cards"] == []

    def test_e2e_openrouter_check_key_save_and_10_question_practice_over_tcp(self, live_app_server):
        base_url, app, or_state = live_app_server

        with httpx.Client(base_url=base_url, timeout=15.0) as http:
            # 1. Invalid key -> 401 handled cleanly, NOT persisted
            bad_check = http.post(
                "/api/settings/test",
                json={"ai_provider": "openrouter", "ai_model": "openai/gpt-4o-mini", "api_key": "sk-or-v1-bad"},
            ).json()
            assert bad_check["valid"] is False
            assert bad_check["status_code"] == 401
            assert "sk-or-v1-bad" not in json.dumps(bad_check)
            assert http.get("/api/settings").json()["has_api_key"] is False

            # 2. Missing model -> 404 handled cleanly
            bad_model = http.post(
                "/api/settings/test",
                json={"ai_provider": "openrouter", "ai_model": "vendor/does-not-exist", "api_key": "sk-or-v1-live-valid"},
            ).json()
            assert bad_model["valid"] is False
            assert bad_model["status_code"] == 404

            # 3. Valid key -> 200 valid, still NOT persisted until Save
            ok_check = http.post(
                "/api/settings/test",
                json={"ai_provider": "openrouter", "ai_model": "openai/gpt-4o-mini", "api_key": "sk-or-v1-live-valid"},
            ).json()
            assert ok_check["valid"] is True
            assert ok_check["status_code"] == 200
            assert http.get("/api/settings").json()["has_api_key"] is False

            # 4. Save valid key and enable hybrid AI mode
            http.post(
                "/api/settings",
                json={
                    "ai_provider": "openrouter",
                    "ai_model": "openai/gpt-4o-mini",
                    "api_key": "sk-or-v1-live-valid",
                    "ai_enabled": True,
                },
            )

            # 5. Start 10-question AI practice -> triggers real TCP retry for 2 rejected i+1 items
            start = http.post("/api/ai-practice/start", json={}).json()
            assert len(start["questions"]) == 10
            assert start["meta"]["retries_used"] == 1
            assert or_state["gen_calls"] == 2
            sid = start["session_id"]

            # 6. Submit 2 wrong and 8 right answers over TCP
            # Verify AI practice hint endpoint works before answering
            hint_res = http.post(f"/api/ai-practice/{sid}/hint", json={"question_id": start["questions"][0]["id"]})
            assert hint_res.status_code == 200
            assert hint_res.json()["used_hint"] is True
            assert hint_res.json()["hint"]

            for i, q in enumerate(start["questions"]):
                ans = "WRONG_ANSWER" if i < 2 else "valid english response"
                res = http.post(f"/api/ai-practice/{sid}/answer", json={"question_id": q["id"], "answer": ans}).json()
                assert res["source"] == "openrouter"
                assert res["is_correct"] is (i >= 2)
                assert res["added_to_srs"] is (i < 2)

            comp = http.post(f"/api/ai-practice/{sid}/complete").json()
            assert comp["correct_count"] == 8
            assert comp["total"] == 10
            assert comp["srs_added_count"] == 2
            assert or_state["grade_calls"] == 10

            # Streak updated, Phase 1 mastery NOT bypassed
            state = http.get("/api/state").json()
            assert state["profile"]["streak_days"] >= 1
            assert state["mastered_topics_count"] == 0
            assert len([c for c in app.config["STORAGE"].get_all_srs_cards() if c.item_type == "error"]) == 2
            # Working model saved automatically after successful AI test/use
            assert "openai/gpt-4o-mini" in state["settings"]["working_models"]["openrouter"]

    def test_e2e_frontend_api_paths_match_flask_routes(self, tmp_path):
        app = create_app(db_path=tmp_path / "route_check.db")
        js = Path(__file__).resolve().parent.parent.joinpath("static/app.js").read_text(encoding="utf-8")

        # Match literal /api/... strings inside quotes or template literals
        raw_paths = set(re.findall(r"""[`"'](/api/[^`"'?\s]+)(?:\?[^`"']*)?[`"']""", js))
        assert raw_paths, "Expected to find /api/ calls in static/app.js"

        # Build regex patterns from Flask url_map rules
        rule_patterns = []
        for rule in app.url_map.iter_rules():
            if not rule.rule.startswith("/api/"):
                continue
            pat = re.sub(r"<[^>]+>", r"[^/]+", rule.rule)
            rule_patterns.append(re.compile(f"^{pat}$"))

        unmatched = []
        for raw in sorted(raw_paths):
            normalized = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", raw)
            if not any(rp.match(normalized) for rp in rule_patterns):
                unmatched.append(raw)

        assert not unmatched, f"Frontend calls unknown API routes: {unmatched}"

    def test_e2e_export_reset_import_roundtrip(self, live_app_server):
        base_url, _app, _or_state = live_app_server
        with httpx.Client(base_url=base_url, timeout=15.0) as http:
            exp_res = http.get("/api/export")
            assert exp_res.status_code == 200
            exported = exp_res.json()
            exported["profile"]["cefr_level"] = "B1+"
            exported["profile"]["diagnostic_completed"] = True
            exported["profile"]["streak_days"] = 7

            reset_res = http.post("/api/reset", json={})
            assert reset_res.status_code == 200
            assert http.get("/api/state").json()["profile"]["diagnostic_completed"] is False

            imp_res = http.post("/api/import", json=exported)
            assert imp_res.status_code == 200
            assert imp_res.json()["ok"] is True

            restored_state = http.get("/api/state").json()
            assert restored_state["profile"]["cefr_level"] == "B1+"
            assert restored_state["profile"]["diagnostic_completed"] is True
            assert restored_state["profile"]["streak_days"] == 7

            rec_res = http.get("/api/errors/recurring?limit=5")
            assert rec_res.status_code == 200
            assert rec_res.json()["total_errors"] == 0

            logs_res = http.get("/api/logs")
            assert logs_res.status_code == 200
            assert "counts" in logs_res.json()
            assert "items" in logs_res.json()
            clear_res = http.post("/api/logs/clear", json={})
            assert clear_res.status_code == 200
            assert clear_res.json()["ok"] is True
