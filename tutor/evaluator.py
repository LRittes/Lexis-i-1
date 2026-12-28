"""Deterministic exercise evaluator with strict feedback and 3-part writing correction."""

import re
from typing import Dict, List, Optional

from tutor.models import EvaluationResult, Exercise

THIRD_PERSON_BASE_VERBS = {
    "work",
    "study",
    "read",
    "write",
    "live",
    "play",
    "like",
    "need",
    "want",
    "use",
    "know",
    "make",
    "take",
    "give",
    "go",
    "do",
    "have",
    "check",
    "review",
    "practice",
    "follow",
    "choose",
    "manage",
    "prepare",
    "create",
    "analyze",
    "explain",
    "plan",
    "learn",
    "help",
}

COMMON_MISSPELLINGS: Dict[str, str] = {
    "necesary": "necessary",
    "neccessary": "necessary",
    "recieve": "receive",
    "beleive": "believe",
    "enviroment": "environment",
    "goverment": "government",
    "definately": "definitely",
    "seperate": "separate",
    "occured": "occurred",
    "studys": "studies",
    "becuase": "because",
    "wich": "which",
    "teh": "the",
    "untill": "until",
}


def _norm(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _norm_sentence(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = cleaned.replace("’", "'")
    cleaned = re.sub(r"[.!?,;]+$", "", cleaned)
    return " ".join(cleaned.split())


def _check_free_write(exercise: Exercise, user_answer: str) -> EvaluationResult:
    raw = (user_answer or "").strip()
    if not raw:
        return EvaluationResult(
            is_correct=False,
            correct_answer=exercise.expected_answer,
            explanation="Resposta vazia. Escreva uma frase completa em ingles seguindo o enunciado.",
            error_type="empty",
            writing_feedback={
                "grammar_spelling": "Nenhuma frase enviada para correcao.",
                "naturalness_vocab": "Escreva pelo menos 4 palavras em ingles com sujeito e verbo.",
                "b2_rewrite": exercise.b2_model or exercise.expected_answer,
            },
        )

    words = re.findall(r"[A-Za-z']+", raw)
    issues: List[str] = []
    error_type: Optional[str] = None

    if len(words) < 3:
        issues.append("A frase esta muito curta; inclua sujeito, verbo e complemento.")
        error_type = "too_short"

    # Spelling check
    low_words = [w.lower() for w in words]
    for w in low_words:
        if w in COMMON_MISSPELLINGS:
            issues.append(f"Ortografia: '{w}' deve ser escrito '{COMMON_MISSPELLINGS[w]}'.")
            error_type = "spelling"

    # Capitalization and ending punctuation
    if raw[0].islower():
        issues.append("Inicie a frase com letra maiuscula.")
        error_type = error_type or "mechanics"
    if raw[-1] not in ".!?":
        issues.append("Finalize a frase com pontuacao adequada (ponto final, interrogacao ou exclamacao).")
        error_type = error_type or "mechanics"

    # Pronoun + bare infinitive agreement check (he/she/it + work -> works)
    for idx in range(len(low_words) - 1):
        subj, nxt = low_words[idx], low_words[idx + 1]
        if subj in {"he", "she", "it"} and nxt in THIRD_PERSON_BASE_VERBS:
            issues.append(
                f"Concordancia he/she/it: apos '{subj}', conjugue '{nxt}' no Present Simple (ex.: adiciona -s/-es ou has/does)."
            )
            error_type = "agreement"
        if subj in {"he", "she", "it"} and nxt in {"don't", "dont"}:
            issues.append(f"Concordancia he/she/it: use 'doesn't' em vez de 'don't' apos '{subj}'.")
            error_type = "agreement"

    # Check Portuguese artifacts
    if any(ch in raw for ch in "ãõçáéíóúâêô"):
        issues.append("Use apenas ingles na resposta produzida.")
        error_type = "language"

    # Target word check if requested
    if exercise.target_word and exercise.target_word.lower() not in raw.lower():
        issues.append(f"Inclua a palavra-alvo '{exercise.target_word}' na sua frase.")
        error_type = error_type or "missing_target"

    if issues:
        grammar_msg = " ".join(issues)
        nat_msg = "Ajuste a estrutura acima antes de ampliar o vocabulario. " + exercise.explanation_pt
        return EvaluationResult(
            is_correct=False,
            correct_answer=exercise.expected_answer,
            explanation=grammar_msg,
            error_type=error_type,
            writing_feedback={
                "grammar_spelling": grammar_msg,
                "naturalness_vocab": nat_msg,
                "b2_rewrite": exercise.b2_model or exercise.expected_answer,
            },
        )

    return EvaluationResult(
        is_correct=True,
        correct_answer=exercise.expected_answer,
        explanation="Estrutura gramatical e ortografia corretas para o objetivo da aula.",
        writing_feedback={
            "grammar_spelling": "Sem erros detectados de gramatica basica, concordancia ou ortografia.",
            "naturalness_vocab": f"Frase clara e direta. {exercise.explanation_pt}",
            "b2_rewrite": exercise.b2_model or exercise.expected_answer,
        },
    )


def evaluate_exercise(exercise: Exercise, user_answer: str) -> EvaluationResult:
    """Evaluate a learner's response strictly against the exercise specification."""
    if exercise.type == "free_write":
        return _check_free_write(exercise, user_answer)

    raw = (user_answer or "").strip()
    if not raw:
        return EvaluationResult(
            is_correct=False,
            correct_answer=exercise.expected_answer,
            explanation=f"Resposta vazia. {exercise.explanation_pt}",
            error_type="empty",
        )

    accepted = [exercise.expected_answer] + list(exercise.accepted_answers)

    if exercise.type == "complete_word":
        valid = {_norm(a) for a in accepted}
        if exercise.prefix and exercise.expected_answer.lower().startswith(exercise.prefix.lower()):
            suffix = exercise.expected_answer[len(exercise.prefix) :]
            valid.add(_norm(suffix))
        is_correct = _norm(raw) in valid
        err_type = None if is_correct else "spelling"
    elif exercise.type == "sentence_order":
        valid = {_norm_sentence(a) for a in accepted}
        is_correct = _norm_sentence(raw) in valid
        err_type = None if is_correct else "syntax"
    elif exercise.type == "error_correction":
        valid = {_norm_sentence(a) for a in accepted}
        is_correct = _norm_sentence(raw) in valid
        err_type = None if is_correct else "grammar"
    else:  # fill_blank
        valid = {_norm(a) for a in accepted}
        is_correct = _norm(raw) in valid
        err_type = None if is_correct else "grammar"

    if is_correct:
        return EvaluationResult(
            is_correct=True,
            correct_answer=exercise.expected_answer,
            explanation=f"Correto. {exercise.explanation_pt}",
        )

    return EvaluationResult(
        is_correct=False,
        correct_answer=exercise.expected_answer,
        explanation=f"Incorreto (voce respondeu '{raw}'). {exercise.explanation_pt}",
        error_type=err_type,
    )
