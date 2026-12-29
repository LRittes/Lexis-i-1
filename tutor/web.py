"""Flask web application factory and REST API for Lexis i+1."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

from flask import Flask, jsonify, render_template, request

from tutor.ai_client import AIClient, DEFAULT_GEMINI_MODEL, DEFAULT_OPENROUTER_MODEL, FailoverAIClient
from tutor.ai_practice import (
    build_practice_hint,
    build_practice_scope,
    generate_practice_batch,
    grade_ai_practice_answer,
    to_public_practice_question,
)
from tutor.base_vocab import BASE_VOCAB, get_base_lemmas, get_translations_map
from tutor.curriculum_data import (
    PHASE_1_TOPICS,
    PHASE_2_PREVIEW,
    get_all_topic_target_lemmas,
    get_topic_by_id,
    get_topic_translations_map,
)
from tutor.diagnostic import (
    evaluate_diagnostic,
    get_diagnostic_questions_public,
    initial_known_vocabulary,
)
from tutor.evaluator import evaluate_exercise
from tutor.models import Exercise, SRSCard
from tutor.progression import (
    compute_topic_statuses,
    evaluate_session_mastery,
    get_language_mode,
    get_remedial_exercise,
    select_lesson_exercises,
)
from tutor.srs import schedule_review
from tutor.storage import Storage
from tutor.tokenizer import analyze_sentence

CONCEPT_LABELS_PT: Dict[str, str] = {
    "pronouns": "Pronomes",
    "to_be": "Verbo to be",
    "he_she_it": "he/she/it",
    "present_simple_s": "Present Simple (-s/-es)",
    "do_does": "Auxiliares do/does",
    "questions": "Perguntas diretas",
    "present_continuous": "Present Continuous",
    "aspect_contrast": "Simple vs Continuous",
    "past_simple": "Past Simple",
    "present_perfect": "Present Perfect",
    "past_contrast": "Past Simple vs Present Perfect",
    "word_order": "Ordem das palavras (SVO)",
    "indirect_questions": "Perguntas indiretas",
    "modals": "Modais",
    "deduction": "Deducao logica",
    "relative_clauses": "Relative clauses",
    "passive_voice": "Voz passiva",
    "conditionals": "Condicionais",
    "connectors": "Conectivos logicos",
    "articles_preps": "Artigos e preposicoes",
    "affixes": "Prefixos e sufixos",
    "word_families": "Familias de palavras",
    "spelling": "Ortografia ativa",
    "academic_vocab": "Vocabulario academico",
    "collocations": "Collocations",
}


def _seed_initial_vocab(store: Storage, mastered_ids: Optional[Set[str]] = None) -> None:
    """Seed A1/A2 base vocabulary plus topic target words marked as unknown until mastered."""
    mastered = mastered_ids or set()
    mastered_targets: Set[str] = set()
    for t in PHASE_1_TOPICS:
        if t.id in mastered:
            for v in t.new_vocab:
                mastered_targets.add(v.lemma.lower())

    all_targets = get_all_topic_target_lemmas()
    initial_known = initial_known_vocabulary(
        base_lemmas=get_base_lemmas(),
        mastered_topic_targets=mastered_targets,
        all_topic_targets=all_targets,
    )

    rows = []
    for lemma, pt, pos, cefr in BASE_VOCAB:
        status = "known" if lemma.lower() in initial_known else "unknown"
        rows.append((lemma.lower(), pt, pos, cefr, status))

    for t in PHASE_1_TOPICS:
        for v in t.new_vocab:
            status = "known" if v.lemma.lower() in mastered_targets else "unknown"
            rows.append((v.lemma.lower(), v.pt_meaning, v.pos, v.cefr, status))

    store.seed_vocabulary(rows, overwrite=False)


GRAMMAR_TAG_LABELS = {
    "academic_vocab": "Vocabulário acadêmico",
    "affixes": "Prefixos e sufixos",
    "articles_preps": "Artigos e preposições",
    "aspect_contrast": "Contraste de aspecto verbal",
    "collocations": "Collocations",
    "conditionals": "Condicionais",
    "connectors": "Conectivos lógicos",
    "deduction": "Modais de dedução",
    "do_does": "Auxiliares do/does",
    "he_she_it": "Concordância he/she/it",
    "indirect_questions": "Perguntas indiretas",
    "modals": "Verbos modais",
    "passive_voice": "Voz passiva",
    "past_contrast": "Past Simple vs Present Perfect",
    "past_simple": "Past Simple",
    "present_continuous": "Present Continuous",
    "present_perfect": "Present Perfect",
    "present_simple_s": "Sufixo -s (Present Simple)",
    "pronouns": "Pronomes",
    "questions": "Formação de perguntas",
    "relative_clauses": "Relative clauses",
    "spelling": "Ortografia (spelling)",
    "to_be": "Verbo to be",
    "word_families": "Famílias de palavras",
    "word_order": "Ordem das palavras",
}


def _build_tag_topic_map() -> Dict[str, tuple]:
    mapping: Dict[str, tuple] = {}
    for topic in PHASE_1_TOPICS:
        for ex in topic.exercises:
            for tag in ex.grammar_tags:
                mapping.setdefault(tag, (topic.id, topic.title))
    return mapping


def _topic_status_sets(store: Storage) -> tuple:
    prog = store.get_topic_progress_map()
    mastered = {tid for tid, row in prog.items() if row["status"] == "mastered"}
    in_progress = {tid for tid, row in prog.items() if row["status"] == "in_progress"}
    return prog, mastered, in_progress


def _find_exercise(topic_id: str, exercise_id: str) -> Exercise:
    topic = get_topic_by_id(topic_id)
    for ex in topic.exercises:
        if ex.id == exercise_id:
            return ex
    raise KeyError(f"Exercise {exercise_id} not found in {topic_id}")


def _build_translations(store: Storage) -> Dict[str, str]:
    merged = get_translations_map()
    merged.update(get_topic_translations_map())
    merged.update(store.get_translations_map())
    return merged


def _instantiate_provider_client(provider: str, api_key: str, model: str, app: Optional[Flask] = None) -> AIClient:
    cfg = {
        "api_key": api_key,
        "ai_provider": provider,
        "ai_model": model,
        "ai_enabled": True,
    }
    factory = app.config.get("AI_CLIENT_FACTORY") if app is not None else None
    if callable(factory):
        return factory(cfg)
    return AIClient(api_key=api_key, provider=provider, model=model)


def _build_ai_client(store: Storage, app: Optional[Flask] = None):
    cfg = store.get_settings_internal()
    primary = cfg["primary_provider"]
    secondary = cfg["secondary_provider"]

    def _creds(prov: str):
        if prov == "gemini":
            return cfg["gemini_direct_api_key"], cfg["gemini_model"]
        return cfg["openrouter_api_key"], cfg["openrouter_model"]

    p_key, p_model = _creds(primary)
    s_key, s_model = _creds(secondary) if secondary in {"openrouter", "gemini"} else (None, None)

    if not cfg["ai_enabled"]:
        return AIClient(api_key=None, provider=primary, model=p_model)

    if p_key and s_key and secondary != primary:
        return FailoverAIClient(
            _instantiate_provider_client(primary, p_key, p_model, app),
            _instantiate_provider_client(secondary, s_key, s_model, app),
        )
    if p_key:
        return _instantiate_provider_client(primary, p_key, p_model, app)
    if s_key:
        return _instantiate_provider_client(secondary, s_key, s_model, app)
    return AIClient(api_key=None, provider=primary, model=p_model)


def create_app(db_path: Optional[Union[str, Path]] = None) -> Flask:
    """Create and configure the Flask app with an isolated SQLite database path."""
    root_dir = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        template_folder=str(root_dir / "templates"),
        static_folder=str(root_dir / "static"),
    )

    resolved_db = Path(db_path) if db_path is not None else root_dir / "data" / "lexis.db"
    store = Storage(resolved_db)
    app.config["STORAGE"] = store
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

    # Ensure initial vocabulary is seeded once
    if store.get_vocab_counts()["total"] == 0:
        _seed_initial_vocab(store)

    @app.get("/")
    def index():
        css_version = int((root_dir / "static" / "styles.css").stat().st_mtime)
        js_version = int((root_dir / "static" / "app.js").stat().st_mtime)
        resp = app.make_response(
            render_template("index.html", css_version=css_version, js_version=js_version)
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/state")
    def api_state():
        profile = store.get_profile()
        prog, mastered, in_progress = _topic_status_sets(store)
        statuses = compute_topic_statuses(PHASE_1_TOPICS, mastered, in_progress)
        due_cards = store.get_due_srs_cards()

        next_topic_id = None
        for t in PHASE_1_TOPICS:
            if statuses[t.id] in {"in_progress", "unlocked"}:
                next_topic_id = t.id
                break
        if next_topic_id is None and PHASE_1_TOPICS:
            next_topic_id = PHASE_1_TOPICS[-1].id

        next_topic = get_topic_by_id(next_topic_id) if next_topic_id else None
        lang_mode = get_language_mode(len(mastered), len(PHASE_1_TOPICS))

        return jsonify(
            {
                "profile": profile,
                "vocab_counts": store.get_vocab_counts(),
                "due_reviews_count": len(due_cards),
                "mastered_topics_count": len(mastered),
                "total_topics_count": len(PHASE_1_TOPICS),
                "language_mode": lang_mode,
                "next_topic_id": next_topic_id,
                "next_topic_title": next_topic.title if next_topic else "",
                "next_topic_toefl": next_topic.toefl_link if next_topic else "",
                "settings": store.get_settings_public(),
            }
        )

    @app.get("/api/diagnostic")
    def api_diagnostic():
        return jsonify({"questions": get_diagnostic_questions_public()})

    @app.post("/api/diagnostic/submit")
    def api_diagnostic_submit():
        body = request.get_json(silent=True) or {}
        answers = body.get("answers") or {}
        result = evaluate_diagnostic(answers)

        store.update_profile(
            cefr_level=result.cefr_level,
            diagnostic_completed=True,
            diagnostic_score=result.score,
        )
        store.record_study_day()

        # Mark calibrated mastered topics and promote their target words
        now_due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        for tid in result.mastered_topics:
            store.set_topic_progress(tid, status="mastered", best_score=1.0, increment_attempts=False)
            topic = get_topic_by_id(tid)
            for v in topic.new_vocab:
                store.set_word_status(v.lemma, "known", pt_meaning=v.pt_meaning, pos=v.pos, cefr=v.cefr)
                store.upsert_srs_card(
                    SRSCard(
                        item_key=f"vocab:{v.lemma.lower()}",
                        item_type="vocab",
                        prompt=v.lemma,
                        answer=v.pt_meaning,
                        interval_days=1,
                        ease_factor=2.5,
                        repetitions=1,
                        lapses=0,
                        due_at=now_due,
                        context_sentence=v.example_en,
                    )
                )

        return jsonify(result.to_dict())

    @app.get("/api/lessons")
    def api_lessons():
        prog, mastered, in_progress = _topic_status_sets(store)
        statuses = compute_topic_statuses(PHASE_1_TOPICS, mastered, in_progress)
        phase_1 = []
        for t in PHASE_1_TOPICS:
            row = prog.get(t.id, {})
            phase_1.append(
                t.to_summary_dict(
                    status=statuses[t.id],
                    best_score=row.get("best_score", 0.0),
                    attempts_count=row.get("attempts_count", 0),
                )
            )
        return jsonify({"phase_1": phase_1, "phase_2_preview": PHASE_2_PREVIEW})

    @app.post("/api/lessons/<topic_id>/start")
    def api_start_lesson(topic_id: str):
        try:
            topic = get_topic_by_id(topic_id)
        except KeyError:
            return jsonify({"error": "Topico nao encontrado."}), 404

        prog, mastered, in_progress = _topic_status_sets(store)
        statuses = compute_topic_statuses(PHASE_1_TOPICS, mastered, in_progress)
        if statuses[topic_id] == "locked":
            return jsonify({"error": "Conclua os pre-requisitos antes de iniciar este topico."}), 400

        known = store.get_known_words()
        translations = _build_translations(store)
        lang_mode = get_language_mode(len(mastered), len(PHASE_1_TOPICS))

        selected, recycled = select_lesson_exercises(
            topic=topic,
            all_topics=PHASE_1_TOPICS,
            mastered_ids=mastered,
            known_words=known,
            limit=5,
        )
        # Fallback if user manually toggled many words unknown so lesson stays usable
        if not selected:
            selected = [ex for ex in topic.exercises if not ex.remedial][:5]

        session_id = store.create_session(topic.id, [ex.id for ex in selected])
        if statuses[topic_id] != "mastered":
            store.set_topic_progress(topic.id, status="in_progress")

        annotated_examples = [
            analyze_sentence(sent, known, translations=translations).to_dict() for sent in topic.examples
        ]
        explanation = (
            topic.explanation_en if lang_mode == "bilingual_en_primary" else topic.explanation_pt
        )
        toefl_tip = topic.toefl_tip_en if lang_mode == "bilingual_en_primary" else topic.toefl_tip_pt

        return jsonify(
            {
                "session_id": session_id,
                "language_mode": lang_mode,
                "topic": {
                    "id": topic.id,
                    "title": topic.title,
                    "module": topic.module,
                    "order": topic.order,
                    "toefl_link": topic.toefl_link,
                    "toefl_tip": toefl_tip,
                    "explanation": explanation,
                    "explanation_pt": topic.explanation_pt,
                    "explanation_en": topic.explanation_en,
                    "new_vocab": [v.to_dict() for v in topic.new_vocab],
                },
                "recycled_concepts": recycled,
                "recycled_labels": [CONCEPT_LABELS_PT.get(c, c) for c in recycled],
                "examples": annotated_examples,
                "exercises": [ex.to_public_dict(language_mode=lang_mode) for ex in selected],
            }
        )

    @app.post("/api/sessions/<session_id>/hint")
    def api_session_hint(session_id: str):
        sess = store.get_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao nao encontrada."}), 404
        body = request.get_json(silent=True) or {}
        ex_id = body.get("exercise_id", "")
        try:
            ex = _find_exercise(sess["topic_id"], ex_id)
        except KeyError:
            return jsonify({"error": "Exercicio nao encontrado."}), 404

        store.mark_hint_used(session_id, ex_id)
        hint_text = ex.hint_pt or f"Revise a regra principal: {ex.explanation_pt.split('.')[0]}."
        return jsonify({"exercise_id": ex_id, "hint": hint_text, "used_hint": True})

    @app.post("/api/sessions/<session_id>/answer")
    def api_session_answer(session_id: str):
        sess = store.get_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao nao encontrada."}), 404
        body = request.get_json(silent=True) or {}
        ex_id = body.get("exercise_id", "")
        user_answer = str(body.get("answer") or "")
        try:
            ex = _find_exercise(sess["topic_id"], ex_id)
        except KeyError:
            return jsonify({"error": "Exercicio nao encontrado."}), 404

        used_hint = ex_id in sess["hints_used"]
        result = evaluate_exercise(ex, user_answer)

        # Optional Gemini enrichment for free_write when configured
        if ex.type == "free_write" and user_answer.strip():
            ai = _build_ai_client(store, app)
            if ai.is_configured:
                ai_fb = ai.evaluate_writing(
                    prompt=ex.prompt_en,
                    user_text=user_answer,
                    cefr_level=store.get_profile()["cefr_level"],
                )
                if ai_fb:
                    result.writing_feedback = ai_fb
                    used_prov = getattr(ai, "last_used_provider", ai.provider)
                    used_model = getattr(ai, "last_used_model", getattr(ai, "model", ""))
                    result.source = used_prov
                    if used_prov in {"openrouter", "gemini"} and used_model:
                        store.record_working_model(used_prov, used_model)

        store.record_attempt(
            session_id=session_id,
            exercise_id=ex_id,
            user_answer=user_answer,
            is_correct=result.is_correct,
            used_hint=used_hint,
            error_type=result.error_type,
            grammar_tags=ex.grammar_tags,
        )

        # Check if learner hit 2 consecutive errors -> propose simplified remedial drill
        remedial_payload = None
        if not result.is_correct:
            topic = get_topic_by_id(sess["topic_id"])
            attempts = store.get_session_attempts(session_id)
            remedial_ex = get_remedial_exercise(
                topic=topic,
                recent_attempts=attempts,
                used_ids=set(sess["exercise_ids"]),
            )
            if remedial_ex:
                store.append_exercise_to_session(session_id, remedial_ex.id)
                _prog, mastered, _in_prog = _topic_status_sets(store)
                lang_mode = get_language_mode(len(mastered), len(PHASE_1_TOPICS))
                remedial_payload = remedial_ex.to_public_dict(language_mode=lang_mode)

        payload = result.to_dict()
        payload["used_hint"] = used_hint
        payload["remedial_exercise"] = remedial_payload
        return jsonify(payload)

    @app.post("/api/sessions/<session_id>/complete")
    def api_session_complete(session_id: str):
        sess = store.get_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao nao encontrada."}), 404

        attempts = store.get_session_attempts(session_id)
        # Grade based on the latest attempt per exercise ID in the session
        latest_by_ex: Dict[str, Dict[str, Any]] = {}
        for att in attempts:
            latest_by_ex[att["exercise_id"]] = att
        graded = list(latest_by_ex.values())

        summary = evaluate_session_mastery(graded)
        topic = get_topic_by_id(sess["topic_id"])

        store.complete_session(
            session_id=session_id,
            score=summary.score,
            mastered=summary.mastered,
            review_items=summary.review_items,
        )
        store.record_study_day()

        prog_before, mastered_before, in_prog_before = _topic_status_sets(store)
        statuses_before = compute_topic_statuses(PHASE_1_TOPICS, mastered_before, in_prog_before)

        new_status = "mastered" if summary.mastered else "in_progress"
        store.set_topic_progress(
            topic.id,
            status=new_status,
            best_score=summary.score,
            increment_attempts=True,
        )

        # Promote target vocabulary and schedule SRS cards upon mastery
        now_utc = datetime.now(timezone.utc)
        if summary.mastered:
            due_next = (now_utc + timedelta(days=1)).isoformat()
            for v in topic.new_vocab:
                store.set_word_status(v.lemma, "known", pt_meaning=v.pt_meaning, pos=v.pos, cefr=v.cefr)
                store.upsert_srs_card(
                    SRSCard(
                        item_key=f"vocab:{v.lemma.lower()}",
                        item_type="vocab",
                        prompt=v.lemma,
                        answer=v.pt_meaning,
                        interval_days=1,
                        ease_factor=2.5,
                        repetitions=1,
                        lapses=0,
                        due_at=due_next,
                        context_sentence=v.example_en,
                    )
                )
            store.upsert_srs_card(
                SRSCard(
                    item_key=f"topic:{topic.id}",
                    item_type="topic",
                    prompt=topic.title,
                    answer=topic.explanation_pt,
                    interval_days=3,
                    ease_factor=2.5,
                    repetitions=2,
                    lapses=0,
                    due_at=(now_utc + timedelta(days=3)).isoformat(),
                    context_sentence=topic.examples[0] if topic.examples else "",
                )
            )
        else:
            # Put topic target vocab into learning state and schedule quick review
            due_soon = (now_utc + timedelta(days=1)).isoformat()
            for v in topic.new_vocab:
                existing = store.get_word(v.lemma)
                if not existing or existing["status"] != "known":
                    store.set_word_status(v.lemma, "learning", pt_meaning=v.pt_meaning, pos=v.pos, cefr=v.cefr)
            store.upsert_srs_card(
                SRSCard(
                    item_key=f"topic:{topic.id}",
                    item_type="topic",
                    prompt=topic.title,
                    answer=topic.explanation_pt,
                    interval_days=1,
                    ease_factor=2.3,
                    repetitions=0,
                    lapses=1,
                    due_at=due_soon,
                    context_sentence=topic.examples[0] if topic.examples else "",
                )
            )

        _prog_after, mastered_after, in_prog_after = _topic_status_sets(store)
        statuses_after = compute_topic_statuses(PHASE_1_TOPICS, mastered_after, in_prog_after)
        unlocked_topics = [
            tid for tid, st in statuses_after.items() if st == "unlocked" and statuses_before.get(tid) == "locked"
        ]

        out = summary.to_dict()
        out["topic_id"] = topic.id
        out["topic_title"] = topic.title
        out["unlocked_topics"] = unlocked_topics
        out["promoted_vocab"] = [v.to_dict() for v in topic.new_vocab] if summary.mastered else []
        return jsonify(out)

    @app.get("/api/vocabulary")
    def api_vocabulary():
        status = request.args.get("status")
        query = request.args.get("q")
        sort_by = request.args.get("sort_by", "lemma")
        sort_dir = request.args.get("sort_dir", "asc")
        items = store.list_vocabulary(
            status=status,
            query=query,
            limit=600,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        return jsonify({"items": items, "counts": store.get_vocab_counts()})

    @app.post("/api/vocabulary/toggle")
    def api_vocabulary_toggle():
        body = request.get_json(silent=True) or {}
        lemma = str(body.get("lemma") or "").strip().lower()
        status = str(body.get("status") or "").strip().lower()
        if not lemma:
            return jsonify({"error": "Lema obrigatorio."}), 400
        if status not in {"known", "learning", "unknown"}:
            return jsonify({"error": "Status invalido."}), 400
        pt_meaning = body.get("pt_meaning")
        updated = store.set_word_status(lemma, status, pt_meaning=pt_meaning)
        return jsonify(updated)

    @app.post("/api/analyze-sentence")
    def api_analyze_sentence():
        body = request.get_json(silent=True) or {}
        sentence = str(body.get("sentence") or "")
        known = store.get_known_words()
        translations = _build_translations(store)
        return jsonify(analyze_sentence(sentence, known, translations=translations).to_dict())

    @app.post("/api/lessons/<topic_id>/extra-i1")
    def api_extra_i1(topic_id: str):
        try:
            topic = get_topic_by_id(topic_id)
        except KeyError:
            return jsonify({"error": "Topico nao encontrado."}), 404

        known = store.get_known_words()
        translations = _build_translations(store)
        target_item = topic.new_vocab[0]
        fallback_sent = target_item.example_en or topic.examples[0]
        fallback_pt = f"Foco na palavra '{target_item.lemma}' ({target_item.pt_meaning})."

        ai = _build_ai_client(store, app)
        result = ai.generate_extra_i1(
            topic_title=topic.title,
            known_words=known,
            target_word=target_item.lemma,
            fallback_sentence=fallback_sent,
            fallback_pt=fallback_pt,
            translations=translations,
        )
        if result.get("source") in {"openrouter", "gemini"}:
            store.record_working_model(
                result["source"],
                getattr(ai, "last_used_model", getattr(ai, "model", "")),
            )
            if result.get("failover_used"):
                store.add_log(
                    "info",
                    "failover",
                    f"Failover automático para {result['source']} ao gerar exemplo extra.",
                    str(result.get("failover_reason") or getattr(ai, "last_error_detail", "")),
                )
        elif ai.is_configured:
            store.add_log(
                "warning",
                "extra_i1",
                "IA indisponível — exemplo local validado usado.",
                str(getattr(ai, "last_error_detail", "") or getattr(ai, "last_error_reason", "")),
            )
        return jsonify(result)

    @app.post("/api/ai-practice/start")
    def api_ai_practice_start():
        ai = _build_ai_client(store, app)
        if not ai.is_configured:
            return jsonify(
                {"error": "Configure e ative sua chave da OpenRouter ou Gemini em Configuracoes para usar a pratica com IA."}
            ), 400

        body = request.get_json(silent=True) or {}
        selected_topic_id = (body.get("topic_id") or "").strip() or None
        raw_count = body.get("count", 10)
        if raw_count is None or raw_count == "":
            question_count = 10
        elif isinstance(raw_count, bool):
            return jsonify({"error": "Quantidade de questoes invalida. Escolha um numero entre 1 e 30."}), 400
        else:
            try:
                question_count = int(raw_count)
            except (TypeError, ValueError):
                return jsonify({"error": "Quantidade de questoes invalida. Escolha um numero entre 1 e 30."}), 400
            if not (1 <= question_count <= 30):
                return jsonify({"error": "Quantidade de questoes invalida. Escolha um numero entre 1 e 30."}), 400

        _prog, mastered, in_progress = _topic_status_sets(store)
        statuses = compute_topic_statuses(PHASE_1_TOPICS, mastered, in_progress)
        next_topic_id = next(
            (t.id for t in PHASE_1_TOPICS if statuses[t.id] in {"in_progress", "unlocked"}),
            PHASE_1_TOPICS[-1].id if PHASE_1_TOPICS else None,
        )
        recent_errors = store.get_recent_error_tags(limit=8)
        scope = build_practice_scope(
            all_topics=PHASE_1_TOPICS,
            mastered_ids=mastered,
            next_topic_id=next_topic_id,
            recent_error_tags=recent_errors,
            selected_topic_id=selected_topic_id,
        )

        known = store.get_known_words()
        translations = _build_translations(store)
        try:
            questions, meta = generate_practice_batch(ai, scope, known, count=question_count, max_retries=1)
        except Exception as exc:
            detail = getattr(ai, "last_error_detail", "")
            store.add_log(
                "error",
                "ai_practice_start",
                f"Falha ao gerar questões com IA: {exc}",
                detail,
            )
            payload = {"error": f"Falha ao gerar questoes com IA: {exc}"}
            if detail:
                payload["detail"] = detail
            return jsonify(payload), 502

        if not questions:
            store.add_log(
                "error",
                "ai_practice_start",
                "A IA não retornou questões válidas na regra i+1.",
                str(getattr(ai, "last_error_detail", "") or getattr(ai, "last_error_reason", "")),
            )
            return jsonify({"error": "A IA nao retornou questoes validas na regra i+1. Tente novamente."}), 502

        if meta.get("provider") in {"openrouter", "gemini"} and meta.get("model"):
            store.record_working_model(meta["provider"], meta["model"])
        if meta.get("failover_used"):
            store.add_log(
                "info",
                "failover",
                f"Failover automático para {meta.get('provider')} ao gerar prática com IA.",
                str(meta.get("failover_reason") or ""),
            )

        sid = store.create_ai_practice_session(selected_topic_id, questions, meta)
        public_questions = [
            to_public_practice_question(q, known, translations=translations) for q in questions
        ]
        return jsonify(
            {
                "session_id": sid,
                "mode": scope["mode"],
                "topics": scope["topic_summaries"],
                "meta": meta,
                "questions": public_questions,
            }
        )

    @app.post("/api/ai-practice/<session_id>/hint")
    def api_ai_practice_hint(session_id: str):
        sess = store.get_ai_practice_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao de pratica com IA nao encontrada."}), 404
        body = request.get_json(silent=True) or {}
        qid = str(body.get("question_id") or "")
        question = next((q for q in sess["questions"] if q["id"] == qid), None)
        if not question:
            return jsonify({"error": "Questao nao encontrada."}), 404
        return jsonify({"question_id": qid, "hint": build_practice_hint(question), "used_hint": True})

    @app.post("/api/ai-practice/<session_id>/answer")
    def api_ai_practice_answer(session_id: str):
        sess = store.get_ai_practice_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao de pratica com IA nao encontrada."}), 404

        body = request.get_json(silent=True) or {}
        qid = str(body.get("question_id") or "")
        user_answer = str(body.get("answer") or "")
        question = next((q for q in sess["questions"] if q["id"] == qid), None)
        if not question:
            return jsonify({"error": "Questao nao encontrada."}), 404

        ai = _build_ai_client(store, app)
        cefr = store.get_profile()["cefr_level"]
        graded = grade_ai_practice_answer(ai, question, user_answer, cefr)
        if graded.get("source") in {"openrouter", "gemini"}:
            store.record_working_model(
                graded["source"],
                getattr(ai, "last_used_model", getattr(ai, "model", "")),
            )
            if graded.get("failover_used"):
                store.add_log(
                    "info",
                    "failover",
                    f"Failover automático para {graded['source']} ao corrigir questão.",
                    str(graded.get("failover_reason") or ""),
                )
        elif ai.is_configured and user_answer.strip():
            store.add_log(
                "warning",
                "ai_practice_grade",
                "IA indisponível — correção determinística usada.",
                str(getattr(ai, "last_error_detail", "") or getattr(ai, "last_error_reason", "")),
            )

        added_to_srs = False
        needs_ai_review = bool(graded.get("needs_ai_review"))
        difficulty = "easy" if str(body.get("difficulty") or "hard").strip().lower() == "easy" else "hard"
        used_hint = bool(body.get("used_hint"))
        if not needs_ai_review and (not graded["is_correct"] or difficulty == "easy" or used_hint):
            due_tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            prompt_text = (
                question.get("sentence_pt")
                or question.get("sentence")
                or " ".join(question.get("tokens") or [])
                or question["prompt_pt"]
            )
            item_key = f"error:ai:{session_id[:8]}:{qid}"
            if not graded["is_correct"]:
                ease_init = 2.3
            elif difficulty == "easy" and used_hint:
                ease_init = 2.35
            else:
                ease_init = 2.4
            store.upsert_srs_card(
                SRSCard(
                    item_key=item_key,
                    item_type="error" if not graded["is_correct"] else "review",
                    prompt=f"{question['prompt_pt']} ({prompt_text})",
                    answer=graded["correct_answer"],
                    interval_days=1,
                    ease_factor=ease_init,
                    repetitions=0,
                    lapses=1 if not graded["is_correct"] else 0,
                    due_at=due_tomorrow,
                    context_sentence=question.get("full_sentence") or "",
                )
            )
            added_to_srs = True

        stored_entry = {
            **graded,
            "user_answer": user_answer,
            "added_to_srs": added_to_srs,
            "difficulty": difficulty,
            "used_hint": used_hint,
        }
        store.record_ai_practice_answer(session_id, qid, stored_entry, increment_srs=added_to_srs)
        return jsonify(stored_entry)

    @app.post("/api/ai-practice/<session_id>/complete")
    def api_ai_practice_complete(session_id: str):
        sess = store.get_ai_practice_session(session_id)
        if not sess:
            return jsonify({"error": "Sessao de pratica com IA nao encontrada."}), 404

        total = len(sess["questions"])
        answers = sess["answers"]
        correct_count = sum(1 for a in answers.values() if a.get("is_correct"))
        score = (correct_count / total) if total > 0 else 0.0
        error_tags = sorted(
            {
                str(a.get("error_tag"))
                for a in answers.values()
                if a.get("is_correct") is False and a.get("error_tag")
            }
        )
        store.complete_ai_practice_session(session_id, score)
        profile = store.record_study_day()
        return jsonify(
            {
                "total": total,
                "correct_count": correct_count,
                "score": round(score, 4),
                "srs_added_count": sess["srs_added_count"],
                "error_tags": error_tags,
                "streak_days": profile["streak_days"],
            }
        )

    @app.get("/api/reviews/due")
    def api_reviews_due():
        cards = store.get_due_srs_cards()
        return jsonify({"cards": [c.to_dict() for c in cards]})

    @app.post("/api/reviews/answer")
    def api_reviews_answer():
        body = request.get_json(silent=True) or {}
        item_key = str(body.get("item_key") or "")
        is_correct = bool(body.get("is_correct"))
        difficulty = "easy" if str(body.get("difficulty") or "hard").strip().lower() == "easy" else "hard"
        used_hint = bool(body.get("used_hint"))
        card = store.get_srs_card(item_key)
        if not card:
            return jsonify({"error": "Cartao nao encontrado."}), 404
        updated = schedule_review(card, is_correct=is_correct, difficulty=difficulty, used_hint=used_hint)
        store.upsert_srs_card(updated)
        store.record_study_day()
        return jsonify({"card": updated.to_dict()})

    @app.get("/api/settings")
    def api_get_settings():
        return jsonify(store.get_settings_public())

    @app.get("/api/settings/key")
    def api_get_settings_key():
        raw = store.get_settings_internal()
        requested_provider = (request.args.get("provider") or "").strip().lower()
        if requested_provider == "openrouter":
            prov = "openrouter"
            key = raw["openrouter_api_key"] or ""
        elif requested_provider == "gemini":
            prov = "gemini"
            key = raw["gemini_direct_api_key"] or ""
        else:
            prov = raw["primary_provider"]
            key = raw["api_key"] or ""
        resp = jsonify(
            {
                "has_api_key": bool(key),
                "ai_provider": prov,
                "api_key": key,
            }
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/settings")
    def api_set_settings():
        body = request.get_json(silent=True) or {}
        try:
            updated = store.set_settings(
                api_key=body.get("api_key"),
                gemini_api_key=body.get("gemini_api_key"),
                ai_provider=body.get("ai_provider"),
                ai_model=body.get("ai_model"),
                ai_enabled=body.get("ai_enabled"),
                clear_api_key=bool(body.get("clear_api_key")),
                openrouter_api_key=body.get("openrouter_api_key"),
                openrouter_model=body.get("openrouter_model"),
                gemini_direct_api_key=body.get("gemini_direct_api_key"),
                gemini_model=body.get("gemini_model"),
                primary_provider=body.get("primary_provider"),
                secondary_provider=body.get("secondary_provider"),
                clear_provider=body.get("clear_provider"),
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(updated)

    @app.post("/api/settings/test")
    def api_test_settings():
        body = request.get_json(silent=True) or {}
        saved = store.get_settings_internal()

        provider = str(body.get("ai_provider") or saved["primary_provider"] or "openrouter").strip().lower()
        if provider not in {"openrouter", "gemini"}:
            return jsonify({"valid": False, "message": f"Provedor não suportado: {provider}."}), 400

        saved_key_for_prov = saved["gemini_direct_api_key"] if provider == "gemini" else saved["openrouter_api_key"]
        saved_model_for_prov = saved["gemini_model"] if provider == "gemini" else saved["openrouter_model"]
        default_model = DEFAULT_GEMINI_MODEL if provider == "gemini" else DEFAULT_OPENROUTER_MODEL

        raw_model = str(body.get("ai_model") or "").strip()
        model = raw_model or saved_model_for_prov or default_model
        if provider == "gemini" and "/" in model:
            model = DEFAULT_GEMINI_MODEL

        raw_key = body.get("api_key")
        if raw_key is None or not str(raw_key).strip():
            raw_key = body.get("gemini_api_key")
        if raw_key is not None and str(raw_key).strip():
            candidate_key = str(raw_key).strip()
        elif saved_key_for_prov:
            candidate_key = saved_key_for_prov
        else:
            candidate_key = ""

        if not candidate_key:
            label = "OpenRouter" if provider == "openrouter" else "Gemini"
            return jsonify({"valid": False, "message": f"Informe uma chave de API para {label} para testar."}), 400

        client = _instantiate_provider_client(provider, candidate_key, model, app)
        check_res = client.test_connection()
        if check_res.get("valid"):
            check_res["working_models"] = store.record_working_model(
                check_res.get("provider") or provider,
                check_res.get("model") or model,
            )
        else:
            store.add_log(
                "error",
                "settings_test",
                f"Falha ao validar chave ({provider}/{model}).",
                str(check_res.get("detail") or check_res.get("message") or ""),
            )
        return jsonify(check_res)

    @app.get("/api/logs")
    def api_list_logs():
        level = request.args.get("level", "all")
        raw_limit = request.args.get("limit", "100")
        try:
            limit = max(1, min(500, int(raw_limit)))
        except (TypeError, ValueError):
            limit = 100
        return jsonify(
            {
                "items": store.list_logs(level=None if level == "all" else level, limit=limit),
                "counts": store.get_log_counts(),
            }
        )

    @app.post("/api/logs/clear")
    def api_clear_logs():
        deleted = store.clear_logs()
        return jsonify({"ok": True, "deleted": deleted})

    @app.get("/api/errors/recurring")
    def api_recurring_errors():
        raw_limit = request.args.get("limit", "8")
        try:
            limit = max(1, min(25, int(raw_limit)))
        except (TypeError, ValueError):
            limit = 8

        all_items = store.get_recurring_errors(limit=100)
        total_errors = sum(item["count"] for item in all_items)
        _, mastered, in_progress = _topic_status_sets(store)
        statuses = compute_topic_statuses(PHASE_1_TOPICS, mastered, in_progress)
        tag_topics = _build_tag_topic_map()

        enriched = []
        for item in all_items[:limit]:
            tag = item["tag"]
            topic_id, topic_title = tag_topics.get(tag, (None, None))
            topic_unlocked = bool(topic_id and statuses.get(topic_id) != "locked")
            enriched.append(
                {
                    **item,
                    "label": GRAMMAR_TAG_LABELS.get(tag, tag.replace("_", " ").capitalize()),
                    "topic_id": topic_id,
                    "topic_title": topic_title,
                    "topic_unlocked": topic_unlocked,
                }
            )
        return jsonify({"total_errors": total_errors, "items": enriched})

    @app.get("/api/export")
    def api_export():
        return jsonify(store.export_state())

    @app.post("/api/import")
    def api_import():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Arquivo de backup inválido: envie um objeto JSON."}), 400
        try:
            summary = store.import_state(payload)
        except (ValueError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"ok": True, "summary": summary})

    @app.post("/api/reset")
    def api_reset():
        store.reset_learning_state()
        _seed_initial_vocab(store, mastered_ids=set())
        # Reset topic target words back to unknown
        for t in PHASE_1_TOPICS:
            for v in t.new_vocab:
                store.set_word_status(v.lemma, "unknown", pt_meaning=v.pt_meaning, pos=v.pos, cefr=v.cefr)
        return jsonify({"ok": True})

    return app
