"""AI-generated 10-question practice sessions with strict local i+1 validation and SRS error tracking."""

from typing import Any, Dict, List, Optional, Set, Tuple

from tutor.ai_client import AIClient
from tutor.models import Exercise, Topic
from tutor.evaluator import evaluate_exercise
from tutor.tokenizer import analyze_sentence

AI_PRACTICE_TYPES = (
    "fill_blank",
    "translate_pt_en",
    "error_correction",
    "sentence_order",
    "complete_word",
)

# Reserved for Etapa 2B (audio dictation / listening)
FUTURE_PRACTICE_TYPES = ("audio_dictation",)


def build_practice_scope(
    all_topics: List[Topic],
    mastered_ids: Set[str],
    next_topic_id: Optional[str],
    recent_error_tags: List[str],
    selected_topic_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build topic, recycling, target vocab, and error tag scope for AI question generation."""
    by_id = {t.id: t for t in all_topics}
    recycled_tags: Set[str] = set()
    for tid in mastered_ids:
        if tid in by_id:
            recycled_tags.update(by_id[tid].grammar_tags)

    if selected_topic_id and selected_topic_id in by_id:
        topics = [by_id[selected_topic_id]]
        mode = "single_topic"
    else:
        mode = "smart_mix"
        picked: List[Topic] = [t for t in all_topics if t.id in mastered_ids]
        if next_topic_id and next_topic_id in by_id and all(t.id != next_topic_id for t in picked):
            picked.append(by_id[next_topic_id])
        if not picked and all_topics:
            picked = [all_topics[0]]
        topics = picked

    target_words: List[str] = []
    seen_targets: Set[str] = set()
    for t in topics:
        for v in t.new_vocab:
            lm = v.lemma.lower()
            if lm not in seen_targets:
                seen_targets.add(lm)
                target_words.append(lm)

    return {
        "mode": mode,
        "topics": topics,
        "topic_summaries": [{"id": t.id, "title": t.title} for t in topics],
        "recycled_tags": sorted(recycled_tags),
        "error_tags": list(dict.fromkeys(recent_error_tags)),
        "target_words": target_words,
    }


def validate_ai_question_i1(
    question: Dict[str, Any],
    known_words: Set[str],
) -> Tuple[bool, str, List[str]]:
    """Validate structure and strict i+1 rule (unknown_count <= 1) for an AI-generated question."""
    if not isinstance(question, dict):
        return False, "invalid_object", []

    qtype = str(question.get("type") or "").strip()
    if qtype not in AI_PRACTICE_TYPES:
        return False, "unsupported_type", []

    expected = str(question.get("expected_answer") or "").strip()
    if not expected:
        return False, "missing_expected_answer", []

    if qtype == "sentence_order":
        tokens = question.get("tokens")
        if not isinstance(tokens, list) or len(tokens) < 2:
            return False, "missing_tokens", []
    elif qtype == "complete_word":
        prefix = str(question.get("prefix") or "").strip()
        if not prefix:
            return False, "missing_prefix", []
        if not str(question.get("sentence") or "").strip():
            return False, "missing_sentence", []
    elif qtype == "translate_pt_en":
        if not str(question.get("sentence_pt") or "").strip():
            return False, "missing_sentence_pt", []
    else:
        if not str(question.get("sentence") or "").strip():
            return False, "missing_sentence", []

    full_sentence = str(question.get("full_sentence") or "").strip()
    if not full_sentence:
        full_sentence = expected if qtype in {"translate_pt_en", "error_correction", "sentence_order"} else str(question.get("sentence") or "").strip()
    if not full_sentence:
        return False, "missing_full_sentence", []

    analysis = analyze_sentence(full_sentence, known_words)
    if analysis.unknown_count > 1:
        return False, "too_hard", analysis.unknown_lemmas

    return True, "", []


def _normalize_question(raw: Dict[str, Any], index: int) -> Dict[str, Any]:
    qtype = str(raw.get("type") or "fill_blank").strip()
    expected = str(raw.get("expected_answer") or "").strip()
    full_sentence = str(raw.get("full_sentence") or "").strip()
    if not full_sentence and qtype in {"translate_pt_en", "error_correction", "sentence_order"}:
        full_sentence = expected
    return {
        "id": f"aiq_{index + 1}",
        "type": qtype,
        "topic_id": str(raw.get("topic_id") or ""),
        "prompt_pt": str(raw.get("prompt_pt") or "Responda a questao em ingles:"),
        "sentence": str(raw.get("sentence") or ""),
        "sentence_pt": str(raw.get("sentence_pt") or ""),
        "tokens": list(raw.get("tokens") or []),
        "prefix": str(raw.get("prefix") or ""),
        "full_sentence": full_sentence,
        "expected_answer": expected,
        "grammar_tags": list(raw.get("grammar_tags") or []),
        "explanation_pt": str(raw.get("explanation_pt") or ""),
    }


def generate_practice_batch(
    client: AIClient,
    scope: Dict[str, Any],
    known_words: Set[str],
    count: int = 10,
    max_retries: int = 1,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Generate a batch of AI questions, validate strict i+1, and retry only rejected slots."""
    if not client.is_configured:
        raise ValueError("Configure e ative sua chave da OpenRouter ou Gemini em Configuracoes.")

    initial_raw = client.generate_practice_questions(
        count=count,
        topic_summaries=scope["topic_summaries"],
        known_words=known_words,
        target_words=scope["target_words"],
        recycled_tags=scope["recycled_tags"],
        error_tags=scope["error_tags"],
        required_types=list(AI_PRACTICE_TYPES),
    )
    if not initial_raw:
        raise RuntimeError("Nao foi possivel gerar as questoes com o provedor de IA configurado.")

    accepted: List[Dict[str, Any]] = []
    rejected_words: Set[str] = set()
    rejected_count = 0

    for item in initial_raw:
        ok, _reason, bad_lemmas = validate_ai_question_i1(item, known_words)
        if ok and len(accepted) < count:
            accepted.append(_normalize_question(item, len(accepted)))
        else:
            rejected_count += 1
            rejected_words.update(bad_lemmas)

    retries_used = 0
    while len(accepted) < count and retries_used < max_retries:
        retries_used += 1
        needed = count - len(accepted)
        present_types = {q["type"] for q in accepted}
        preferred_types = [t for t in AI_PRACTICE_TYPES if t not in present_types] or list(AI_PRACTICE_TYPES)
        retry_raw = client.generate_practice_questions(
            count=needed,
            topic_summaries=scope["topic_summaries"],
            known_words=known_words,
            target_words=scope["target_words"],
            recycled_tags=scope["recycled_tags"],
            error_tags=scope["error_tags"],
            required_types=preferred_types,
            avoid_words=sorted(rejected_words),
        )
        if not retry_raw:
            break
        for item in retry_raw:
            ok, _reason, bad_lemmas = validate_ai_question_i1(item, known_words)
            if ok and len(accepted) < count:
                accepted.append(_normalize_question(item, len(accepted)))
            else:
                rejected_words.update(bad_lemmas)

    meta = {
        "requested": count,
        "generated_valid": len(accepted),
        "rejected_initial": rejected_count,
        "retries_used": retries_used,
        "provider": getattr(client, "last_used_provider", client.provider),
        "model": getattr(client, "last_used_model", client.model),
        "failover_used": bool(getattr(client, "used_failover", False)),
        "failover_reason": str(getattr(client, "failover_reason", "")),
    }
    return accepted, meta


def to_public_practice_question(
    question: Dict[str, Any],
    known_words: Set[str],
    translations: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Strip expected answers and attach i+1 clickable token analysis for English sentences."""
    public: Dict[str, Any] = {
        "id": question["id"],
        "type": question["type"],
        "topic_id": question.get("topic_id", ""),
        "prompt_pt": question["prompt_pt"],
        "sentence": question.get("sentence", ""),
        "sentence_pt": question.get("sentence_pt", ""),
        "tokens": question.get("tokens", []),
        "prefix": question.get("prefix", ""),
        "grammar_tags": question.get("grammar_tags", []),
    }
    if question["type"] in {"fill_blank", "error_correction", "complete_word"} and question.get("sentence"):
        # Mask blank underscores while annotating surrounding words
        public["tokens_analysis"] = analyze_sentence(
            question["sentence"], known_words, translations=translations
        ).to_dict()
    return public


def grade_ai_practice_answer(
    client: AIClient,
    question: Dict[str, Any],
    user_answer: str,
    cefr_level: str,
) -> Dict[str, Any]:
    """Grade an AI practice answer with AI first, falling back to deterministic check on failure."""
    raw_ans = (user_answer or "").strip()
    if client.is_configured and raw_ans:
        ai_res = client.grade_practice_answer(question, raw_ans, cefr_level)
        if ai_res is not None:
            return {
                "is_correct": ai_res["is_correct"],
                "explanation": ai_res["explanation_pt"],
                "correct_answer": ai_res["corrected_answer"],
                "b2_rewrite": ai_res["b2_rewrite"],
                "error_tag": ai_res["error_tag"],
                "source": getattr(client, "last_used_provider", client.provider),
                "failover_used": bool(getattr(client, "used_failover", False)),
                "failover_reason": str(getattr(client, "failover_reason", "")),
            }

    # Safe deterministic fallback
    mapped_type = "error_correction" if question["type"] == "translate_pt_en" else question["type"]
    ex = Exercise(
        id=question["id"],
        type=mapped_type,
        prompt_pt=question["prompt_pt"],
        prompt_en=question["prompt_pt"],
        sentence=question.get("sentence") or question.get("sentence_pt") or "",
        expected_answer=question["expected_answer"],
        explanation_pt=question.get("explanation_pt") or "Compare sua resposta com a frase de referencia.",
        grammar_tags=question.get("grammar_tags", []),
        prefix=question.get("prefix", ""),
        tokens=question.get("tokens", []),
    )
    det = evaluate_exercise(ex, raw_ans)
    return {
        "is_correct": det.is_correct,
        "explanation": det.explanation,
        "correct_answer": det.correct_answer,
        "b2_rewrite": question.get("full_sentence") or question["expected_answer"],
        "error_tag": (question.get("grammar_tags") or ["general"])[0],
        "source": "deterministic_fallback",
    }
