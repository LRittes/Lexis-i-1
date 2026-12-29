"""Domain dataclasses for the Lexis i+1 English tutor."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class TokenAnalysis:
    text: str
    is_word: bool
    lemma: Optional[str] = None
    lemmas: List[str] = field(default_factory=list)
    is_proper_noun: bool = False
    is_known: bool = True
    is_i_plus_1: bool = False
    pt_meaning: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "is_word": self.is_word,
            "lemma": self.lemma,
            "lemmas": self.lemmas,
            "is_proper_noun": self.is_proper_noun,
            "is_known": self.is_known,
            "is_i_plus_1": self.is_i_plus_1,
            "pt_meaning": self.pt_meaning,
        }


@dataclass
class SentenceAnalysis:
    text: str
    tokens: List[TokenAnalysis]
    unknown_lemmas: List[str]
    unknown_count: int
    status: str  # "review" | "i_plus_1" | "too_hard"
    is_i_plus_1: bool
    is_valid_input: bool
    new_word: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "tokens": [t.to_dict() for t in self.tokens],
            "unknown_lemmas": self.unknown_lemmas,
            "unknown_count": self.unknown_count,
            "status": self.status,
            "is_i_plus_1": self.is_i_plus_1,
            "is_valid_input": self.is_valid_input,
            "new_word": self.new_word,
        }


@dataclass
class VocabItem:
    lemma: str
    pt_meaning: str
    pos: str = "word"
    cefr: str = "A2"
    example_en: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "lemma": self.lemma,
            "pt_meaning": self.pt_meaning,
            "pos": self.pos,
            "cefr": self.cefr,
            "example_en": self.example_en,
        }


@dataclass
class Exercise:
    id: str
    type: str  # fill_blank | sentence_order | complete_word | error_correction | free_write
    prompt_pt: str
    prompt_en: str
    sentence: str
    expected_answer: str
    explanation_pt: str
    grammar_tags: List[str] = field(default_factory=list)
    accepted_answers: List[str] = field(default_factory=list)
    explanation_en: str = ""
    hint_pt: str = ""
    hint_en: str = ""
    tokens: List[str] = field(default_factory=list)
    prefix: str = ""
    base_word: str = ""
    target_word: str = ""
    difficulty: int = 1
    remedial: bool = False
    toefl_link: str = ""
    b2_model: str = ""

    def to_public_dict(self, language_mode: str = "pt_explanations") -> Dict[str, Any]:
        prompt = self.prompt_en if language_mode == "bilingual_en_primary" else self.prompt_pt
        hard_prompts_pt = {
            "fill_blank": "Complete a lacuna:",
            "complete_word": "Complete a palavra:",
            "error_correction": "Corrija a frase:",
            "sentence_order": "Ordene as palavras:",
        }
        hard_prompts_en = {
            "fill_blank": "Complete the blank:",
            "complete_word": "Complete the word:",
            "error_correction": "Correct the sentence:",
            "sentence_order": "Put the words in order:",
        }
        base_word = (self.base_word or "").strip()
        if not base_word and self.type in {"complete_word", "fill_blank"}:
            expected = (self.expected_answer or "").strip()
            if expected and " " not in expected:
                from tutor.tokenizer import lemmatize

                base_word = lemmatize(expected)

        prompt_hard_pt = hard_prompts_pt.get(self.type, self.prompt_pt)
        prompt_hard_en = hard_prompts_en.get(self.type, self.prompt_en)
        prompt_hard = prompt_hard_en if language_mode == "bilingual_en_primary" else prompt_hard_pt
        starter_tokens: List[str] = (
            self.expected_answer.split()[:2]
            if self.type == "sentence_order" and (self.expected_answer or "").strip()
            else []
        )
        return {
            "id": self.id,
            "type": self.type,
            "prompt": prompt,
            "prompt_pt": self.prompt_pt,
            "prompt_en": self.prompt_en,
            "prompt_hard": prompt_hard,
            "prompt_hard_pt": prompt_hard_pt,
            "prompt_hard_en": prompt_hard_en,
            "sentence": self.sentence,
            "grammar_tags": self.grammar_tags,
            "tokens": self.tokens,
            "starter_tokens": starter_tokens,
            "prefix": self.prefix,
            "base_word": base_word,
            "target_word": self.target_word,
            "difficulty": self.difficulty,
            "remedial": self.remedial,
            "toefl_link": self.toefl_link,
        }


@dataclass
class Topic:
    id: str
    title: str
    module: str
    order: int
    prerequisites: List[str]
    grammar_tags: List[str]
    toefl_link: str
    explanation_pt: str
    explanation_en: str
    examples: List[str]
    new_vocab: List[VocabItem]
    exercises: List[Exercise]
    toefl_tip_pt: str = ""
    toefl_tip_en: str = ""
    phase: int = 1

    def to_summary_dict(self, status: str = "locked", best_score: float = 0.0, attempts_count: int = 0) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "module": self.module,
            "order": self.order,
            "phase": self.phase,
            "prerequisites": self.prerequisites,
            "grammar_tags": self.grammar_tags,
            "toefl_link": self.toefl_link,
            "status": status,
            "best_score": best_score,
            "attempts_count": attempts_count,
            "new_vocab": [v.to_dict() for v in self.new_vocab],
        }


@dataclass
class SRSCard:
    item_key: str
    item_type: str  # "vocab" | "topic" | "error"
    prompt: str
    answer: str
    interval_days: int
    ease_factor: float
    repetitions: int
    lapses: int
    due_at: str
    last_reviewed_at: Optional[str] = None
    context_sentence: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "item_key": self.item_key,
            "item_type": self.item_type,
            "prompt": self.prompt,
            "answer": self.answer,
            "interval_days": self.interval_days,
            "ease_factor": round(self.ease_factor, 2),
            "repetitions": self.repetitions,
            "lapses": self.lapses,
            "due_at": self.due_at,
            "last_reviewed_at": self.last_reviewed_at,
            "context_sentence": self.context_sentence,
        }


@dataclass
class EvaluationResult:
    is_correct: bool
    correct_answer: str
    explanation: str
    error_type: Optional[str] = None
    writing_feedback: Optional[Dict[str, str]] = None
    source: str = "deterministic"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_correct": self.is_correct,
            "correct_answer": self.correct_answer,
            "explanation": self.explanation,
            "error_type": self.error_type,
            "writing_feedback": self.writing_feedback,
            "source": self.source,
        }


@dataclass
class SessionSummary:
    total: int
    raw_correct: int
    unassisted_correct: int
    hints_used: int
    score: float
    mastered: bool
    review_items: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "raw_correct": self.raw_correct,
            "unassisted_correct": self.unassisted_correct,
            "hints_used": self.hints_used,
            "score": round(self.score, 4),
            "mastered": self.mastered,
            "review_items": self.review_items,
        }
