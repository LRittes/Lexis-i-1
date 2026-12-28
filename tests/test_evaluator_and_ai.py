"""Tests for deterministic exercise evaluator and optional Gemini AI client."""

import json
import httpx
import pytest

from tutor.ai_client import GeminiClient
from tutor.evaluator import evaluate_exercise
from tutor.models import Exercise


class TestDeterministicEvaluator:
    def test_fill_blank_accepts_case_and_whitespace_variants(self):
        ex = Exercise(
            id="f1",
            type="fill_blank",
            prompt_pt="Complete:",
            prompt_en="Complete:",
            sentence="She ___ every day.",
            expected_answer="works",
            explanation_pt="Terceira pessoa do singular exige -s.",
            grammar_tags=["he_she_it"],
        )
        ok = evaluate_exercise(ex, "  Works ")
        assert ok.is_correct is True
        bad = evaluate_exercise(ex, "work")
        assert bad.is_correct is False
        assert "Terceira pessoa" in bad.explanation
        assert bad.correct_answer == "works"

    def test_sentence_order_validates_exact_syntax(self):
        ex = Exercise(
            id="o1",
            type="sentence_order",
            prompt_pt="Ordene as palavras:",
            prompt_en="Order the words:",
            sentence="Does she work here?",
            expected_answer="Does she work here?",
            accepted_answers=["Does she work here?"],
            explanation_pt="Perguntas com she usam Does antes do sujeito.",
            grammar_tags=["do_does", "he_she_it"],
            tokens=["here", "she", "Does", "work"],
        )
        assert evaluate_exercise(ex, "Does she work here?").is_correct is True
        assert evaluate_exercise(ex, "does she work here").is_correct is True
        wrong = evaluate_exercise(ex, "She does work here?")
        assert wrong.is_correct is False
        assert "Does" in wrong.explanation

    def test_complete_word_accepts_full_word_or_suffix(self):
        ex = Exercise(
            id="c1",
            type="complete_word",
            prompt_pt="Complete a palavra:",
            prompt_en="Complete the word:",
            sentence="The report is nec____ for the class.",
            expected_answer="necessary",
            prefix="nec",
            explanation_pt="necessary tem um c e dois s.",
            grammar_tags=["spelling"],
        )
        assert evaluate_exercise(ex, "necessary").is_correct is True
        assert evaluate_exercise(ex, "essary").is_correct is True
        bad = evaluate_exercise(ex, "ecesary")
        assert bad.is_correct is False
        assert bad.correct_answer == "necessary"

    def test_error_correction_rejects_partial_fix(self):
        ex = Exercise(
            id="e1",
            type="error_correction",
            prompt_pt="Corrija a frase:",
            prompt_en="Correct the sentence:",
            sentence="She don't like the plan.",
            expected_answer="She doesn't like the plan.",
            accepted_answers=["She does not like the plan."],
            explanation_pt="Com she no presente simples, use doesn't (does not).",
            grammar_tags=["he_she_it", "do_does"],
        )
        assert evaluate_exercise(ex, "She doesn't like the plan.").is_correct is True
        assert evaluate_exercise(ex, "She does not like the plan.").is_correct is True
        partial = evaluate_exercise(ex, "She don't likes the plan.")
        assert partial.is_correct is False

    def test_free_write_returns_three_part_feedback_and_rejects_empty(self):
        ex = Exercise(
            id="w1",
            type="free_write",
            prompt_pt="Escreva uma frase sobre o que ela faz todos os dias.",
            prompt_en="Write one sentence about what she does every day.",
            sentence="",
            expected_answer="She reviews her notes every day.",
            explanation_pt="Use he/she/it + verbo com -s.",
            grammar_tags=["he_she_it"],
        )
        empty = evaluate_exercise(ex, "   ")
        assert empty.is_correct is False
        assert empty.writing_feedback is not None
        assert {"grammar_spelling", "naturalness_vocab", "b2_rewrite"} <= set(empty.writing_feedback.keys())

        bad_grammar = evaluate_exercise(ex, "She work every day.")
        assert bad_grammar.is_correct is False
        assert "he/she/it" in bad_grammar.writing_feedback["grammar_spelling"].lower()

        good = evaluate_exercise(ex, "She works every day and studies English.")
        assert good.is_correct is True
        assert good.writing_feedback["b2_rewrite"]


class TestGeminiClient:
    def test_without_api_key_returns_safe_fallback(self):
        client = GeminiClient(api_key=None)
        extra = client.generate_extra_i1(
            topic_title="Present Simple (he/she/it)",
            known_words={"she", "read", "a", "every", "day", "book"},
            target_word="reliable",
            fallback_sentence="She reads a reliable book.",
        )
        assert extra["source"] == "local_fallback"
        assert extra["sentence"] == "She reads a reliable book."
        assert extra["analysis"]["unknown_count"] <= 1

    def test_rejects_ai_sentence_violating_i_plus_1_and_falls_back(self):
        def handler(request):
            payload = {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "sentence": "She meticulously scrutinized an unprecedented hypothesis.",
                                            "pt_translation": "Ela analisou meticulosamente uma hipotese sem precedentes.",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
            return httpx.Response(200, json=payload)

        transport = httpx.MockTransport(handler)
        client = GeminiClient(api_key="test-key", transport=transport)
        extra = client.generate_extra_i1(
            topic_title="Present Simple (he/she/it)",
            known_words={"she", "read", "a", "every", "day", "book"},
            target_word="reliable",
            fallback_sentence="She reads a reliable book.",
        )
        assert extra["source"] == "local_fallback_rejected_ai"
        assert extra["analysis"]["unknown_count"] <= 1

    def test_accepts_valid_ai_i1_sentence_and_parses_writing_feedback(self):
        call_count = {"n": 0}

        def handler(request):
            call_count["n"] += 1
            if call_count["n"] == 1:
                body = {"sentence": "She reads a reliable book.", "pt_translation": "Ela le um livro confiavel."}
            else:
                body = {
                    "grammar_spelling": "Sem erros gramaticais.",
                    "naturalness_vocab": "Frase clara e direta.",
                    "b2_rewrite": "She consistently consults a reliable source each day.",
                }
            payload = {"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]}
            return httpx.Response(200, json=payload)

        client = GeminiClient(api_key="test-key", transport=httpx.MockTransport(handler))
        extra = client.generate_extra_i1(
            topic_title="Present Simple (he/she/it)",
            known_words={"she", "read", "a", "book"},
            target_word="reliable",
            fallback_sentence="Fallback.",
        )
        assert extra["source"] == "gemini"
        assert extra["analysis"]["is_i_plus_1"] is True
        assert extra["analysis"]["new_word"] == "reliable"

        fb = client.evaluate_writing(
            prompt="Write about her routine.",
            user_text="She reads a book every day.",
            cefr_level="A2",
        )
        assert fb is not None
        assert fb["b2_rewrite"].startswith("She consistently")


class TestOpenRouterClient:
    def test_sends_bearer_auth_model_and_parses_fenced_json(self):
        from tutor.ai_client import AIClient, DEFAULT_OPENROUTER_URL

        captured = {}

        def handler(request):
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            content = '```json\n{"sentence": "She reads a reliable book.", "pt_translation": "Ela le um livro confiavel."}\n```'
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            model="openai/gpt-4o-mini",
            transport=httpx.MockTransport(handler),
        )
        extra = client.generate_extra_i1(
            topic_title="Present Simple (he/she/it)",
            known_words={"she", "read", "a", "book"},
            target_word="reliable",
            fallback_sentence="Fallback.",
        )
        assert captured["url"] == DEFAULT_OPENROUTER_URL
        assert captured["auth"] == "Bearer sk-or-v1-test"
        assert captured["body"]["model"] == "openai/gpt-4o-mini"
        assert captured["body"]["messages"][0]["role"] == "user"
        assert extra["source"] == "openrouter"
        assert extra["analysis"]["is_i_plus_1"] is True
        assert extra["analysis"]["new_word"] == "reliable"

    def test_rejects_openrouter_sentence_violating_i_plus_1(self):
        from tutor.ai_client import AIClient

        def handler(request):
            body = {
                "sentence": "She meticulously scrutinized an unprecedented hypothesis.",
                "pt_translation": "Muito dificil.",
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            transport=httpx.MockTransport(handler),
        )
        extra = client.generate_extra_i1(
            topic_title="Present Simple (he/she/it)",
            known_words={"she", "read", "a", "book"},
            target_word="reliable",
            fallback_sentence="She reads a reliable book.",
        )
        assert extra["source"] == "local_fallback_rejected_ai"
        assert extra["analysis"]["unknown_count"] <= 1

    def test_openrouter_evaluate_writing_returns_three_parts(self):
        from tutor.ai_client import AIClient

        def handler(request):
            body = {
                "grammar_spelling": "Sem erros.",
                "naturalness_vocab": "Direto e claro.",
                "b2_rewrite": "She reviews her notes consistently every evening.",
            }
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})

        client = AIClient(
            api_key="sk-or-v1-test",
            provider="openrouter",
            transport=httpx.MockTransport(handler),
        )
        fb = client.evaluate_writing(
            prompt="Write about her routine.",
            user_text="She reads notes every evening.",
            cefr_level="A2",
        )
        assert fb is not None
        assert set(fb.keys()) == {"grammar_spelling", "naturalness_vocab", "b2_rewrite"}
        assert fb["b2_rewrite"].startswith("She reviews")


class TestAIClientTestConnection:
    def test_empty_key_returns_invalid_without_http_call(self):
        from tutor.ai_client import AIClient

        called = {"n": 0}

        def handler(request):
            called["n"] += 1
            return httpx.Response(200, json={})

        client = AIClient(api_key="", provider="openrouter", transport=httpx.MockTransport(handler))
        res = client.test_connection()
        assert res["valid"] is False
        assert called["n"] == 0

    def test_openrouter_valid_key_returns_ok_with_latency(self):
        from tutor.ai_client import AIClient, DEFAULT_OPENROUTER_URL

        captured = {}

        def handler(request):
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        client = AIClient(
            api_key="sk-or-v1-valid",
            provider="openrouter",
            model="openai/gpt-4o-mini",
            transport=httpx.MockTransport(handler),
        )
        res = client.test_connection()
        assert res["valid"] is True
        assert res["status_code"] == 200
        assert res["provider"] == "openrouter"
        assert res["model"] == "openai/gpt-4o-mini"
        assert isinstance(res["latency_ms"], int)
        assert captured["url"] == DEFAULT_OPENROUTER_URL
        assert captured["auth"] == "Bearer sk-or-v1-valid"
        assert captured["body"]["max_tokens"] == 8

    @pytest.mark.parametrize(
        "status_code,expected_word",
        [
            (401, "inválida"),
            (402, "crédito"),
            (404, "modelo"),
        ],
    )
    def test_openrouter_error_statuses_return_clear_message_without_leaking_key(
        self, status_code, expected_word
    ):
        from tutor.ai_client import AIClient

        secret = "sk-or-v1-supersecret-leak-check"

        def handler(request):
            return httpx.Response(status_code, json={"error": {"message": f"Upstream {status_code}"}})

        client = AIClient(
            api_key=secret,
            provider="openrouter",
            model="vendor/missing-model",
            transport=httpx.MockTransport(handler),
        )
        res = client.test_connection()
        assert res["valid"] is False
        assert res["status_code"] == status_code
        assert expected_word in res["message"].lower()
        assert secret not in json.dumps(res)

    def test_gemini_valid_and_forbidden_key(self):
        from tutor.ai_client import AIClient

        ok_client = AIClient(
            api_key="AIzaValidKey",
            provider="gemini",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
            ),
        )
        ok = ok_client.test_connection()
        assert ok["valid"] is True
        assert ok["provider"] == "gemini"

        bad_client = AIClient(
            api_key="AIzaBadKey",
            provider="gemini",
            transport=httpx.MockTransport(lambda req: httpx.Response(403, json={"error": {"message": "API key invalid"}})),
        )
        bad = bad_client.test_connection()
        assert bad["valid"] is False
        assert bad["status_code"] == 403
        assert "AIzaBadKey" not in json.dumps(bad)

    def test_gemini_ignores_openrouter_vendor_model_and_builds_dynamic_endpoint(self):
        from tutor.ai_client import AIClient, DEFAULT_GEMINI_MODEL

        captured_urls = []

        def handler(request):
            captured_urls.append(str(request.url))
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

        c_default = AIClient(
            api_key="AIzaDirect",
            provider="gemini",
            model="google/gemini-2.0-flash-001",
            transport=httpx.MockTransport(handler),
        )
        res1 = c_default.test_connection()
        assert res1["valid"] is True
        assert res1["model"] == DEFAULT_GEMINI_MODEL
        assert f"/models/{DEFAULT_GEMINI_MODEL}:generateContent" in captured_urls[0]

        c_custom = AIClient(
            api_key="AIzaDirect",
            provider="gemini",
            model="gemini-2.5-flash-lite",
            transport=httpx.MockTransport(handler),
        )
        res2 = c_custom.test_connection()
        assert res2["valid"] is True
        assert res2["model"] == "gemini-2.5-flash-lite"
        assert "/models/gemini-2.5-flash-lite:generateContent" in captured_urls[1]

    @pytest.mark.parametrize("status_code", [400, 401, 403, 429])
    def test_test_connection_preserves_full_long_error_detail_and_scrubs_key(self, status_code):
        from tutor.ai_client import AIClient

        secret = "sk-or-v1-long-secret-token+xyz/123"
        long_tail = "END_OF_PROVIDER_DIAGNOSTIC_MARKER"
        long_msg = (
            f"Provider rejected request with key {secret}. "
            + ("Additional diagnostic context explaining quota limits, retry policy, and project settings. " * 5)
            + long_tail
        )
        assert len(long_msg) > 300

        client = AIClient(
            api_key=secret,
            provider="openrouter",
            model="openai/gpt-4o-mini",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(status_code, json={"error": {"message": long_msg}})
            ),
        )
        res = client.test_connection()
        assert res["valid"] is False
        assert res["status_code"] == status_code
        assert long_tail in res["detail"]
        assert len(res["detail"]) > 300
        assert secret not in json.dumps(res)
        assert "[oculta]" in res["detail"]
        if status_code in {400, 429}:
            assert long_tail in res["message"]
        else:
            assert secret not in res["message"]

    def test_test_connection_network_error_populates_scrubbed_detail(self):
        import urllib.parse
        from tutor.ai_client import AIClient

        secret = "AIza+Secret/NetworkKey=999"
        encoded = urllib.parse.quote(secret, safe="")

        def handler(req):
            raise httpx.ConnectError(f"Failed connecting with ?key={encoded} and raw={secret}")

        client = AIClient(
            api_key=secret,
            provider="gemini",
            transport=httpx.MockTransport(handler),
        )
        res = client.test_connection()
        assert res["valid"] is False
        assert res["status_code"] is None
        assert res["detail"]
        assert secret not in json.dumps(res)
        assert encoded not in json.dumps(res)
        assert "[oculta]" in res["detail"]

    def test_openrouter_429_provider_returned_error_extracts_metadata_and_scrubs_secret(self):
        from tutor.ai_client import AIClient

        secret = "sk-or-v1-meta-secret-999"
        # 1. Both provider_name and JSON raw error message
        client1 = AIClient(
            api_key=secret,
            provider="openrouter",
            model="google/gemma-3-27b-it:free",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    429,
                    json={
                        "error": {
                            "message": "Provider returned error",
                            "code": 429,
                            "metadata": {
                                "provider_name": "Google AI Studio",
                                "raw": json.dumps({"error": {"message": f"Upstream quota exceeded for {secret}"}}),
                            },
                        }
                    },
                )
            ),
        )
        res1 = client1.test_connection()
        assert res1["valid"] is False
        assert res1["status_code"] == 429
        assert "Google AI Studio" in res1["detail"]
        assert "Upstream quota exceeded" in res1["detail"]
        assert "upstream" in res1["message"].lower()
        assert secret not in json.dumps(res1)
        assert "[oculta]" in res1["detail"]

        # 2. Only provider_name
        client2 = AIClient(
            api_key=secret,
            provider="openrouter",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    429,
                    json={"error": {"message": "Provider returned error", "metadata": {"provider_name": "Venice"}}},
                )
            ),
        )
        res2 = client2.test_connection()
        assert res2["detail"] == "Provider returned error (Venice)"

        # 3. Only plain-text raw metadata
        client3 = AIClient(
            api_key=secret,
            provider="openrouter",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    429,
                    json={"error": {"message": "Provider returned error", "metadata": {"raw": "temporarily rate-limited"}}},
                )
            ),
        )
        res3 = client3.test_connection()
        assert res3["detail"] == "Provider returned error: temporarily rate-limited"

