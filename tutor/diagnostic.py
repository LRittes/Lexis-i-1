"""5-item diagnostic test and CEFR/vocabulary initialization."""

from dataclasses import dataclass
from typing import Dict, List, Set

DIAGNOSTIC_ITEMS: List[Dict] = [
    {
        "id": "d1",
        "skill": "grammar_3rd_person",
        "type": "fill_blank",
        "prompt_pt": "Complete com a forma correta do verbo (work):",
        "sentence": "She ___ at the university library every morning.",
        "expected": "works",
        "accepted_answers": ["works"],
        "explanation_pt": "No Present Simple com he/she/it, o verbo principal recebe -s na afirmativa: 'She works'.",
        "toefl_link": "Build a Sentence",
    },
    {
        "id": "d2",
        "skill": "word_order",
        "type": "sentence_order",
        "prompt_pt": "Organize as palavras para formar uma frase natural em ingles:",
        "sentence": "always / She / work / goes / to",
        "tokens": ["always", "She", "work.", "goes", "to"],
        "expected": "She always goes to work.",
        "accepted_answers": ["She always goes to work.", "She always goes to work"],
        "explanation_pt": "Adverbios de frequencia (always) ficam antes do verbo principal (goes), apos o sujeito (She).",
        "toefl_link": "Build a Sentence",
    },
    {
        "id": "d3",
        "skill": "past_vs_perfect",
        "type": "fill_blank",
        "prompt_pt": "Complete com o tempo verbal correto (live):",
        "sentence": "They ___ in this city since 2020.",
        "expected": "have lived",
        "accepted_answers": ["have lived", "'ve lived"],
        "explanation_pt": "Acoes iniciadas no passado que continuam ate agora com 'since' exigem Present Perfect: 'have lived'.",
        "toefl_link": "Write an Email",
    },
    {
        "id": "d4",
        "skill": "vocabulary",
        "type": "fill_blank",
        "prompt_pt": "Qual adjetivo em ingles significa 'confiavel' no contexto academico?",
        "sentence": "A good student always chooses a ___ source for research.",
        "expected": "reliable",
        "accepted_answers": ["reliable"],
        "explanation_pt": "'Reliable' indica uma fonte em que voce pode confiar. E uma palavra frequente em textos do TOEFL 2026.",
        "toefl_link": "Read an Academic Passage",
    },
    {
        "id": "d5",
        "skill": "spelling",
        "type": "complete_word",
        "prompt_pt": "Complete a ortografia correta da palavra (necessario):",
        "sentence": "Daily practice is nec______ for progress.",
        "prefix": "nec",
        "expected": "necessary",
        "accepted_answers": ["necessary", "essary"],
        "explanation_pt": "A grafia correta e 'necessary' (um 'c' e dois 's'). Treino direto para Complete the Words.",
        "toefl_link": "Complete the Words",
    },
]


@dataclass
class DiagnosticResult:
    score: int
    total: int
    cefr_level: str
    mastered_topics: List[str]
    start_topic_id: str
    feedback: List[Dict]

    def to_dict(self) -> Dict:
        return {
            "score": self.score,
            "total": self.total,
            "cefr_level": self.cefr_level,
            "mastered_topics": self.mastered_topics,
            "start_topic_id": self.start_topic_id,
            "feedback": self.feedback,
        }


def _normalize(text: str) -> str:
    return " ".join((text or "").strip().lower().rstrip(".!?").split())


def get_diagnostic_questions_public() -> List[Dict]:
    """Return the 5 diagnostic questions without exposing answers."""
    public = []
    for item in DIAGNOSTIC_ITEMS:
        public.append(
            {
                "id": item["id"],
                "skill": item["skill"],
                "type": item["type"],
                "prompt_pt": item["prompt_pt"],
                "sentence": item["sentence"],
                "tokens": item.get("tokens", []),
                "prefix": item.get("prefix", ""),
                "toefl_link": item["toefl_link"],
            }
        )
    return public


def evaluate_diagnostic(answers: Dict[str, str]) -> DiagnosticResult:
    """Grade the 5 diagnostic items and calibrate initial CEFR level and start topic."""
    score = 0
    feedback: List[Dict] = []
    q1_correct = False

    for item in DIAGNOSTIC_ITEMS:
        qid = item["id"]
        user_raw = (answers.get(qid) or "").strip()
        accepted = {_normalize(a) for a in item["accepted_answers"]}
        is_correct = _normalize(user_raw) in accepted
        if is_correct:
            score += 1
            if qid == "d1":
                q1_correct = True

        feedback.append(
            {
                "id": qid,
                "skill": item["skill"],
                "user_answer": user_raw,
                "is_correct": is_correct,
                "correct_answer": item["expected"],
                "explanation_pt": item["explanation_pt"],
                "toefl_link": item["toefl_link"],
            }
        )

    if score == 5:
        cefr = "B1-"
        mastered = ["g01_pronouns_be", "g02_present_simple_3rd"]
        start_topic = "g03_negatives_questions"
    elif score >= 3:
        cefr = "A2+"
        mastered = ["g01_pronouns_be"] if q1_correct else []
        start_topic = "g02_present_simple_3rd" if q1_correct else "g01_pronouns_be"
    else:
        cefr = "A2"
        mastered = []
        start_topic = "g01_pronouns_be"

    return DiagnosticResult(
        score=score,
        total=len(DIAGNOSTIC_ITEMS),
        cefr_level=cefr,
        mastered_topics=mastered,
        start_topic_id=start_topic,
        feedback=feedback,
    )


def initial_known_vocabulary(
    base_lemmas: Set[str],
    mastered_topic_targets: Set[str],
    all_topic_targets: Set[str],
) -> Set[str]:
    """Return initial known lemmas: base A1/A2 minus unmastered topic +1 targets."""
    unmastered_targets = all_topic_targets - mastered_topic_targets
    return {w.lower() for w in base_lemmas if w.lower() not in unmastered_targets} | {
        w.lower() for w in mastered_topic_targets
    }
