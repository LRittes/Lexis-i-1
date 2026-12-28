"""Optional AI REST client (OpenRouter and Gemini) with strict deterministic i+1 validation."""

import json
import re
import time
import urllib.parse
from typing import Any, Dict, Optional, Set

import httpx

from tutor.tokenizer import analyze_sentence

DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "google/gemini-2.0-flash-001"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/models/{DEFAULT_GEMINI_MODEL}:generateContent"
)

_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _parse_json_text(text: str) -> Optional[Any]:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = _FENCE_PATTERN.search(raw)
        if not match:
            return None
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            return None


class AIClient:
    """Thin optional wrapper supporting OpenRouter (OpenAI-compatible) and Gemini REST APIs."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        provider: str = "openrouter",
        model: Optional[str] = None,
        endpoint: Optional[str] = None,
        timeout: float = 15.0,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.api_key = (api_key or "").strip() or None
        normalized_provider = (provider or "openrouter").strip().lower()
        self.provider = normalized_provider if normalized_provider in {"openrouter", "gemini"} else "openrouter"
        raw_model = (model or "").strip()
        if self.provider == "gemini":
            # Never reuse an OpenRouter "vendor/model" identifier against the direct Gemini API
            if not raw_model or "/" in raw_model:
                self.model = DEFAULT_GEMINI_MODEL
            else:
                self.model = raw_model
            self.endpoint = (
                endpoint
                or f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            )
        else:
            self.model = raw_model or DEFAULT_OPENROUTER_MODEL
            self.endpoint = endpoint or DEFAULT_OPENROUTER_URL
        self.timeout = timeout
        self.transport = transport
        self.last_status_code: Optional[int] = None
        self.last_failed: bool = False
        self.last_error_reason: str = ""
        self.last_error_detail: str = ""
        self.last_used_provider: str = self.provider
        self.last_used_model: str = self.model
        self.used_failover: bool = False
        self.failover_reason: str = ""

    def _scrub_secret(self, text: str) -> str:
        raw = str(text or "")
        if not raw or not self.api_key:
            return raw
        cleaned = raw.replace(self.api_key, "[oculta]")
        encoded = urllib.parse.quote(self.api_key, safe="")
        if encoded and encoded != self.api_key:
            cleaned = cleaned.replace(encoded, "[oculta]")
        return cleaned

    def _extract_error_detail(self, resp: httpx.Response) -> str:
        detail = ""
        try:
            err_json = resp.json()
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = str(err_obj["message"]).strip()
                    metadata = err_obj.get("metadata")
                    if isinstance(metadata, dict):
                        prov_name = str(metadata.get("provider_name") or "").strip()
                        raw_meta = str(metadata.get("raw") or "").strip()
                        if raw_meta:
                            raw_parsed = _parse_json_text(raw_meta)
                            if (
                                isinstance(raw_parsed, dict)
                                and isinstance(raw_parsed.get("error"), dict)
                                and raw_parsed["error"].get("message")
                            ):
                                raw_meta = str(raw_parsed["error"]["message"]).strip()
                        if prov_name and raw_meta:
                            detail = f"{detail} ({prov_name}): {raw_meta}"
                        elif prov_name:
                            detail = f"{detail} ({prov_name})"
                        elif raw_meta:
                            detail = f"{detail}: {raw_meta}"
                elif isinstance(err_obj, str) and err_obj.strip():
                    detail = err_obj
                elif isinstance(err_json.get("message"), str) and err_json["message"].strip():
                    detail = err_json["message"]
        except Exception:
            text = (resp.text or "").strip()
            if text and not text.startswith("<"):
                detail = text
        return self._scrub_secret(detail).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def test_connection(self) -> Dict:
        """Perform a minimal request to validate API key and model without persisting anything."""
        if not self.api_key:
            return {
                "valid": False,
                "provider": self.provider,
                "model": self.model,
                "status_code": None,
                "latency_ms": 0,
                "message": "Informe uma chave de API para testar.",
            }

        start = time.monotonic()
        try:
            with httpx.Client(timeout=10.0, transport=self.transport) as client:
                if self.provider == "openrouter":
                    resp = client.post(
                        self.endpoint,
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "HTTP-Referer": "http://localhost:5000",
                            "X-Title": "Lexis i+1",
                        },
                        json={
                            "model": self.model,
                            "messages": [{"role": "user", "content": "Reply with ok."}],
                            "max_tokens": 8,
                        },
                    )
                else:
                    resp = client.post(
                        self.endpoint,
                        params={"key": self.api_key},
                        json={
                            "contents": [{"parts": [{"text": "Reply with ok."}]}],
                            "generationConfig": {"maxOutputTokens": 8},
                        },
                    )
            latency_ms = int((time.monotonic() - start) * 1000)
        except httpx.HTTPError as exc:
            latency_ms = int((time.monotonic() - start) * 1000)
            return {
                "valid": False,
                "provider": self.provider,
                "model": self.model,
                "status_code": None,
                "latency_ms": latency_ms,
                "message": "Falha de rede ou tempo esgotado ao contatar o provedor.",
                "detail": self._scrub_secret(str(exc)).strip(),
            }

        status = resp.status_code
        if status == 200:
            label = "OpenRouter" if self.provider == "openrouter" else "Gemini"
            return {
                "valid": True,
                "provider": self.provider,
                "model": self.model,
                "status_code": status,
                "latency_ms": latency_ms,
                "message": f"Conexão válida com {label} ({self.model}, {latency_ms} ms).",
            }

        detail = self._extract_error_detail(resp)

        if status in {401, 403}:
            msg = "Chave de API inválida ou sem permissão."
        elif status == 402:
            msg = "Chave reconhecida, mas sem crédito suficiente na conta."
        elif status == 404:
            msg = f"Modelo não encontrado: '{self.model}'. Verifique o identificador do modelo."
        elif status == 429:
            if "provider returned error" in detail.lower():
                msg = (
                    "Limite de requisições atingido no provedor upstream do modelo no OpenRouter. "
                    "Aguarde alguns instantes, troque o modelo ou use sua chave secundária."
                )
            else:
                msg = "Limite de requisições atingido. Tente novamente em instantes."
        elif status == 400:
            msg = "Requisição rejeitada pelo provedor (verifique chave e modelo)."
        else:
            msg = f"Erro retornado pelo provedor (HTTP {status})."

        if detail and status not in {401, 402, 403}:
            msg = f"{msg} Detalhe: {detail}"

        return {
            "valid": False,
            "provider": self.provider,
            "model": self.model,
            "status_code": status,
            "latency_ms": latency_ms,
            "message": msg,
            "detail": detail,
        }

    def _call_json(self, prompt: str, timeout: Optional[float] = None) -> Optional[Any]:
        self.last_status_code = None
        self.last_failed = False
        self.last_error_reason = ""
        self.last_error_detail = ""
        if not self.api_key:
            self.last_failed = True
            self.last_error_reason = "missing_key"
            return None
        try:
            with httpx.Client(timeout=timeout or self.timeout, transport=self.transport) as client:
                if self.provider == "openrouter":
                    resp = client.post(
                        self.endpoint,
                        headers={
                            "Authorization": f"Bearer {self.api_key}",
                            "HTTP-Referer": "http://localhost:5000",
                            "X-Title": "Lexis i+1",
                        },
                        json={
                            "model": self.model,
                            "messages": [{"role": "user", "content": prompt}],
                            "temperature": 0.2,
                            "response_format": {"type": "json_object"},
                        },
                    )
                    self.last_status_code = resp.status_code
                    resp.raise_for_status()
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    parsed = _parse_json_text(content)
                    if parsed is None:
                        self.last_failed = True
                        self.last_error_reason = "invalid_json"
                    return parsed

                resp = client.post(
                    self.endpoint,
                    params={"key": self.api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
                    },
                )
                self.last_status_code = resp.status_code
                resp.raise_for_status()
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = _parse_json_text(text)
                if parsed is None:
                    self.last_failed = True
                    self.last_error_reason = "invalid_json"
                return parsed
        except httpx.HTTPStatusError as exc:
            self.last_status_code = exc.response.status_code
            self.last_failed = True
            self.last_error_reason = f"HTTP {exc.response.status_code}"
            self.last_error_detail = self._extract_error_detail(exc.response)
            return None
        except Exception as exc:
            self.last_failed = True
            self.last_error_reason = "network_error"
            self.last_error_detail = self._scrub_secret(str(exc)).strip()
            return None

    def generate_extra_i1(
        self,
        topic_title: str,
        known_words: Set[str],
        target_word: str,
        fallback_sentence: str,
        fallback_pt: str = "",
        translations: Optional[Dict[str, str]] = None,
    ) -> Dict:
        """Generate an extra sentence and strictly validate it satisfies unknown_count <= 1."""
        if not self.is_configured:
            analysis = analyze_sentence(fallback_sentence, known_words, translations=translations)
            return {
                "source": "local_fallback",
                "sentence": fallback_sentence,
                "pt_translation": fallback_pt,
                "analysis": analysis.to_dict(),
            }

        vocab_sample = ", ".join(sorted(list(known_words))[:120])
        prompt = (
            f"You are an English tutor for TOEFL iBT 2026 prep. Topic: {topic_title}. "
            f"Write ONE short, natural English sentence using ONLY words from this known list: [{vocab_sample}] "
            f"plus at most ONE new target word: '{target_word}'. "
            "Respond strictly as JSON with keys 'sentence' and 'pt_translation' (in Brazilian Portuguese)."
        )
        parsed = self._call_json(prompt)
        if isinstance(parsed, dict) and isinstance(parsed.get("sentence"), str):
            candidate = parsed["sentence"].strip()
            analysis = analyze_sentence(candidate, known_words, translations=translations)
            if analysis.is_valid_input:
                return {
                    "source": self.provider,
                    "sentence": candidate,
                    "pt_translation": str(parsed.get("pt_translation") or ""),
                    "analysis": analysis.to_dict(),
                }
            # AI violated strict i+1 rule; reject and return validated fallback
            fb_analysis = analyze_sentence(fallback_sentence, known_words, translations=translations)
            return {
                "source": "local_fallback_rejected_ai",
                "sentence": fallback_sentence,
                "pt_translation": fallback_pt,
                "analysis": fb_analysis.to_dict(),
            }

        fb_analysis = analyze_sentence(fallback_sentence, known_words, translations=translations)
        return {
            "source": "local_fallback",
            "sentence": fallback_sentence,
            "pt_translation": fallback_pt,
            "analysis": fb_analysis.to_dict(),
        }

    def evaluate_writing(self, prompt: str, user_text: str, cefr_level: str) -> Optional[Dict[str, str]]:
        """Request strict 3-part writing correction from AI; returns None if unavailable."""
        if not self.is_configured or not (user_text or "").strip():
            return None

        llm_prompt = (
            f"Be a direct, technical, objective English tutor (no emojis, no generic praise). "
            f"Student CEFR level: {cefr_level}. Task: {prompt}. Student text: {user_text}. "
            "Explain errors in Brazilian Portuguese and provide a natural B2 rewrite in English. "
            "Respond strictly as JSON with keys: 'grammar_spelling', 'naturalness_vocab', 'b2_rewrite'."
        )
        parsed = self._call_json(llm_prompt)
        if isinstance(parsed, dict) and all(isinstance(parsed.get(k), str) for k in ("grammar_spelling", "naturalness_vocab", "b2_rewrite")):
            return {
                "grammar_spelling": parsed["grammar_spelling"].strip(),
                "naturalness_vocab": parsed["naturalness_vocab"].strip(),
                "b2_rewrite": parsed["b2_rewrite"].strip(),
            }
        return None

    def generate_practice_questions(
        self,
        count: int,
        topic_summaries: list,
        known_words: Set[str],
        target_words: list,
        recycled_tags: list,
        error_tags: list,
        required_types: list,
        avoid_words: Optional[list] = None,
    ) -> Optional[list]:
        """Generate a batch of unique i+1 practice questions in JSON."""
        if not self.is_configured:
            return None

        vocab_sample = ", ".join(sorted(list(known_words))[:180])
        avoid_clause = (
            f"Do NOT use these rejected/unknown words: {', '.join(avoid_words[:40])}. "
            if avoid_words
            else ""
        )
        topics_text = "; ".join(f"{t['id']}: {t['title']}" for t in topic_summaries)
        types_text = ", ".join(required_types)
        targets_text = ", ".join(target_words[:10]) if target_words else "none"
        recycled_text = ", ".join(recycled_tags[:12]) if recycled_tags else "none"
        errors_text = ", ".join(error_tags[:8]) if error_tags else "none"

        llm_prompt = (
            f"Generate exactly {count} unique English practice questions for TOEFL iBT 2026 preparation. "
            f"Topics to cover: [{topics_text}]. "
            f"Recycle these mastered grammar tags naturally: [{recycled_text}]. "
            f"Prioritize weak error tags: [{errors_text}]. "
            f"Allowed question types (include EVERY type at least once, distribute evenly, and vary the order): [{types_text}]. "
            f"STRICT i+1 RULE: Each question's complete English sentence ('full_sentence') must use ONLY words "
            f"from this known vocabulary list [{vocab_sample}] plus at most ONE unknown word (prefer target words: [{targets_text}]). "
            f"{avoid_clause}"
            "Keep sentences short, natural, and varied (avoid memorized textbook clichés). "
            "Field requirements per type: "
            "- fill_blank: sentence with '___', base_word (dictionary/base form of expected_answer, e.g. 'work' for 'works' or 'be' for 'is'), full_sentence, expected_answer (single word). "
            "- translate_pt_en: sentence_pt (Brazilian Portuguese), base_word (optional single key English base word), full_sentence (natural English translation), expected_answer (same as full_sentence). "
            "- error_correction: sentence (with ONE clear grammar/spelling error), base_word (optional base form of the word to fix), full_sentence (corrected), expected_answer (same as full_sentence). "
            "- sentence_order: tokens (shuffled array of words with final punctuation attached to the last word), full_sentence, expected_answer (same as full_sentence). "
            "- complete_word: sentence (with prefix + underscores like 'che___'), prefix (first 2-3 letters), base_word (base/dictionary form of the word, e.g. 'check' for 'checks' or 'rely' for 'reliable'), full_sentence, expected_answer (exact target word as it appears in the sentence, e.g. 'checks'). "
            "Do NOT put base_word or the expected answer inside prompt_pt (keep prompt_pt neutral like 'Complete a palavra:' or 'Complete a lacuna:', because the UI shows base_word in Easy mode and hides it in Hard mode). "
            "Every item MUST include: id (q1..qN), type, topic_id, prompt_pt (direct Portuguese instruction), full_sentence, expected_answer, grammar_tags (array), explanation_pt (concise technical explanation in Portuguese, no emojis, no generic praise). "
            "Respond strictly as JSON: {\"questions\": [ ... ]}."
        )
        req_timeout = max(25.0, min(60.0, 15.0 + count * 1.5))
        parsed = self._call_json(llm_prompt, timeout=req_timeout)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict) and isinstance(parsed.get("questions"), list):
            return parsed["questions"]
        return None

    def grade_practice_answer(
        self,
        question: Dict,
        user_answer: str,
        cefr_level: str,
    ) -> Optional[Dict]:
        """Grade a single AI-generated practice question strictly and return concise technical feedback."""
        if not self.is_configured:
            return None

        qtype = question.get("type")
        raw_ans = (user_answer or "").strip()
        complete_word_clause = ""
        if qtype == "complete_word":
            prefix = str(question.get("prefix") or "").strip()
            base_word = str(question.get("base_word") or "").strip()
            if prefix and raw_ans:
                completed = raw_ans if raw_ans.lower().startswith(prefix.lower()) else f"{prefix}{raw_ans}"
            else:
                completed = raw_ans
            complete_word_clause = (
                f"Base word shown to student: {base_word or '(not specified)'}. "
                f"Prefix already shown before the input box: '{prefix}'. "
                f"Student typed completion: '{raw_ans}'. "
                f"Resulting complete word (prefix + typed suffix, or full word if already prefixed): '{completed}'. "
                "IMPORTANT for complete_word: evaluate the 'Resulting complete word' against the Reference answer. "
                "Do NOT mark the student wrong just because they typed only the missing letters after the shown prefix. "
            )

        llm_prompt = (
            "You are a direct, technical, objective English tutor (no emojis, no generic praise, never mark wrong or partial answers as correct). "
            f"Student CEFR level: {cefr_level}. "
            f"Question type: {qtype}. "
            f"Instruction (PT): {question.get('prompt_pt')}. "
            f"Prompt shown: {question.get('sentence_pt') or question.get('sentence') or ' '.join(question.get('tokens', []))}. "
            f"Reference answer: {question.get('expected_answer')}. "
            f"Student answer: {raw_ans}. "
            f"{complete_word_clause}"
            "Accept valid equivalent English answers (e.g., natural synonyms or contractions) ONLY if grammatically and semantically accurate. "
            "Explain errors in Brazilian Portuguese pointing out WHY (grammar, word order, spelling, or context). "
            "Provide a natural B2 rewrite in English in 'b2_rewrite'. "
            "Respond strictly as JSON with keys: "
            "'is_correct' (boolean), 'explanation_pt' (string), 'corrected_answer' (string), 'b2_rewrite' (string), 'error_tag' (string)."
        )
        parsed = self._call_json(llm_prompt, timeout=18.0)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("is_correct"), bool):
            return None
        return {
            "is_correct": parsed["is_correct"],
            "explanation_pt": str(parsed.get("explanation_pt") or question.get("explanation_pt") or ""),
            "corrected_answer": str(parsed.get("corrected_answer") or question.get("expected_answer") or ""),
            "b2_rewrite": str(parsed.get("b2_rewrite") or question.get("full_sentence") or ""),
            "error_tag": str(parsed.get("error_tag") or (question.get("grammar_tags") or ["general"])[0]),
        }


class FailoverAIClient:
    """Wraps a primary and optional secondary AIClient with automatic failover on errors/limits."""

    def __init__(self, primary: AIClient, secondary: Optional[AIClient] = None):
        self.primary = primary
        self.secondary = secondary if (secondary and secondary.is_configured) else None
        self.provider = primary.provider
        self.model = primary.model
        self.last_used_provider = primary.provider
        self.last_used_model = primary.model
        self.used_failover = False
        self.failover_reason = ""

    @property
    def is_configured(self) -> bool:
        return bool(self.primary.is_configured or (self.secondary and self.secondary.is_configured))

    @property
    def last_error_detail(self) -> str:
        parts = []
        if self.primary.last_failed and self.primary.last_error_detail:
            parts.append(f"{self.primary.provider}: {self.primary.last_error_detail}")
        if self.secondary and self.secondary.last_failed and self.secondary.last_error_detail:
            parts.append(f"{self.secondary.provider}: {self.secondary.last_error_detail}")
        return "\n".join(parts)

    def _reset_tracking(self) -> None:
        self.last_used_provider = self.primary.provider
        self.last_used_model = self.primary.model
        self.used_failover = False
        self.failover_reason = ""
        if self.secondary:
            self.secondary.last_failed = False
            self.secondary.last_error_detail = ""

    def _should_failover_extra(self, res: Dict) -> bool:
        return (
            self.secondary is not None
            and res.get("source") == "local_fallback"
            and self.primary.last_failed
        )

    def generate_extra_i1(
        self,
        topic_title: str,
        known_words: Set[str],
        target_word: str,
        fallback_sentence: str,
        fallback_pt: str = "",
        translations: Optional[Dict[str, str]] = None,
    ) -> Dict:
        self._reset_tracking()
        primary_res = self.primary.generate_extra_i1(
            topic_title=topic_title,
            known_words=known_words,
            target_word=target_word,
            fallback_sentence=fallback_sentence,
            fallback_pt=fallback_pt,
            translations=translations,
        )
        if not self._should_failover_extra(primary_res):
            primary_res["failover_used"] = False
            return primary_res

        reason = self.primary.last_error_reason or "unavailable"
        sec_res = self.secondary.generate_extra_i1(
            topic_title=topic_title,
            known_words=known_words,
            target_word=target_word,
            fallback_sentence=fallback_sentence,
            fallback_pt=fallback_pt,
            translations=translations,
        )
        self.used_failover = True
        self.failover_reason = f"{self.primary.provider}: {reason}"
        if sec_res.get("source") == self.secondary.provider:
            self.last_used_provider = self.secondary.provider
            self.last_used_model = self.secondary.model
        sec_res["failover_used"] = sec_res.get("source") == self.secondary.provider
        sec_res["failover_reason"] = self.failover_reason
        return sec_res

    def evaluate_writing(self, prompt: str, user_text: str, cefr_level: str) -> Optional[Dict[str, str]]:
        self._reset_tracking()
        res = self.primary.evaluate_writing(prompt, user_text, cefr_level)
        if res is not None or self.secondary is None:
            return res
        reason = self.primary.last_error_reason or "unavailable"
        sec_res = self.secondary.evaluate_writing(prompt, user_text, cefr_level)
        if sec_res is not None:
            self.used_failover = True
            self.failover_reason = f"{self.primary.provider}: {reason}"
            self.last_used_provider = self.secondary.provider
            self.last_used_model = self.secondary.model
        return sec_res

    def generate_practice_questions(
        self,
        count: int,
        topic_summaries: list,
        known_words: Set[str],
        target_words: list,
        recycled_tags: list,
        error_tags: list,
        required_types: list,
        avoid_words: Optional[list] = None,
    ) -> Optional[list]:
        self._reset_tracking()
        res = self.primary.generate_practice_questions(
            count=count,
            topic_summaries=topic_summaries,
            known_words=known_words,
            target_words=target_words,
            recycled_tags=recycled_tags,
            error_tags=error_tags,
            required_types=required_types,
            avoid_words=avoid_words,
        )
        if res is not None or self.secondary is None:
            return res
        reason = self.primary.last_error_reason or "unavailable"
        sec_res = self.secondary.generate_practice_questions(
            count=count,
            topic_summaries=topic_summaries,
            known_words=known_words,
            target_words=target_words,
            recycled_tags=recycled_tags,
            error_tags=error_tags,
            required_types=required_types,
            avoid_words=avoid_words,
        )
        if sec_res is not None:
            self.used_failover = True
            self.failover_reason = f"{self.primary.provider}: {reason}"
            self.last_used_provider = self.secondary.provider
            self.last_used_model = self.secondary.model
        return sec_res

    def grade_practice_answer(
        self,
        question: Dict,
        user_answer: str,
        cefr_level: str,
    ) -> Optional[Dict]:
        self._reset_tracking()
        res = self.primary.grade_practice_answer(question, user_answer, cefr_level)
        if res is not None or self.secondary is None:
            return res
        reason = self.primary.last_error_reason or "unavailable"
        sec_res = self.secondary.grade_practice_answer(question, user_answer, cefr_level)
        if sec_res is not None:
            self.used_failover = True
            self.failover_reason = f"{self.primary.provider}: {reason}"
            self.last_used_provider = self.secondary.provider
            self.last_used_model = self.secondary.model
        return sec_res


class GeminiClient(AIClient):
    """Backward-compatible alias defaulting to the Gemini REST API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        endpoint: str = DEFAULT_GEMINI_URL,
        timeout: float = 12.0,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        super().__init__(
            api_key=api_key,
            provider="gemini",
            endpoint=endpoint,
            timeout=timeout,
            transport=transport,
        )
