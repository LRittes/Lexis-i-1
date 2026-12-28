"""Deterministic tokenizer, contraction expander, lemmatizer, and strict i+1 analyzer."""

import re
from typing import Dict, List, Optional, Set

from tutor.models import SentenceAnalysis, TokenAnalysis

TOKEN_PATTERN = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|\d+|[^\sA-Za-z\d]+|\s+")

CONTRACTIONS: Dict[str, List[str]] = {
    "don't": ["do", "not"],
    "doesn't": ["do", "not"],
    "didn't": ["do", "not"],
    "isn't": ["be", "not"],
    "aren't": ["be", "not"],
    "wasn't": ["be", "not"],
    "weren't": ["be", "not"],
    "haven't": ["have", "not"],
    "hasn't": ["have", "not"],
    "hadn't": ["have", "not"],
    "won't": ["will", "not"],
    "wouldn't": ["will", "not"],
    "can't": ["can", "not"],
    "cannot": ["can", "not"],
    "couldn't": ["can", "not"],
    "shouldn't": ["should", "not"],
    "mustn't": ["must", "not"],
    "needn't": ["need", "not"],
    "she's": ["she", "be"],
    "he's": ["he", "be"],
    "it's": ["it", "be"],
    "that's": ["that", "be"],
    "there's": ["there", "be"],
    "here's": ["here", "be"],
    "what's": ["what", "be"],
    "who's": ["who", "be"],
    "where's": ["where", "be"],
    "i'm": ["i", "be"],
    "you're": ["you", "be"],
    "we're": ["we", "be"],
    "they're": ["they", "be"],
    "i've": ["i", "have"],
    "you've": ["you", "have"],
    "we've": ["we", "have"],
    "they've": ["they", "have"],
    "i'll": ["i", "will"],
    "you'll": ["you", "will"],
    "he'll": ["he", "will"],
    "she'll": ["she", "will"],
    "it'll": ["it", "will"],
    "we'll": ["we", "will"],
    "they'll": ["they", "will"],
    "i'd": ["i", "would"],
    "you'd": ["you", "would"],
    "he'd": ["he", "would"],
    "she'd": ["she", "would"],
    "we'd": ["we", "would"],
    "they'd": ["they", "would"],
    "let's": ["let", "us"],
    "o'clock": ["o'clock"],
}

IRREGULAR_LEMMAS: Dict[str, str] = {
    "am": "be",
    "is": "be",
    "are": "be",
    "was": "be",
    "were": "be",
    "been": "be",
    "being": "be",
    "has": "have",
    "had": "have",
    "having": "have",
    "does": "do",
    "did": "do",
    "done": "do",
    "doing": "do",
    "went": "go",
    "gone": "go",
    "goes": "go",
    "going": "go",
    "wrote": "write",
    "written": "write",
    "writing": "write",
    "took": "take",
    "taken": "take",
    "taking": "take",
    "made": "make",
    "making": "make",
    "said": "say",
    "says": "say",
    "saw": "see",
    "seen": "see",
    "gave": "give",
    "given": "give",
    "giving": "give",
    "spoke": "speak",
    "spoken": "speak",
    "speaking": "speak",
    "knew": "know",
    "known": "know",
    "found": "find",
    "thought": "think",
    "told": "tell",
    "became": "become",
    "left": "leave",
    "felt": "feel",
    "brought": "bring",
    "began": "begin",
    "begun": "begin",
    "beginning": "begin",
    "kept": "keep",
    "held": "hold",
    "stood": "stand",
    "heard": "hear",
    "meant": "mean",
    "met": "meet",
    "paid": "pay",
    "sat": "sit",
    "sitting": "sit",
    "led": "lead",
    "read": "read",
    "grew": "grow",
    "grown": "grow",
    "sent": "send",
    "built": "build",
    "spent": "spend",
    "understood": "understand",
    "drew": "draw",
    "drawn": "draw",
    "broke": "break",
    "broken": "break",
    "chose": "choose",
    "chosen": "choose",
    "drove": "drive",
    "driven": "drive",
    "driving": "drive",
    "ate": "eat",
    "eaten": "eat",
    "fell": "fall",
    "fallen": "fall",
    "forgot": "forget",
    "forgotten": "forget",
    "got": "get",
    "gotten": "get",
    "getting": "get",
    "came": "come",
    "coming": "come",
    "ran": "run",
    "running": "run",
    "swam": "swim",
    "swum": "swim",
    "swimming": "swim",
    "bought": "buy",
    "taught": "teach",
    "caught": "catch",
    "lost": "lose",
    "won": "win",
    "winning": "win",
    "slept": "sleep",
    "sold": "sell",
    "put": "put",
    "putting": "put",
    "cut": "cut",
    "cutting": "cut",
    "set": "set",
    "setting": "set",
    "hit": "hit",
    "hurt": "hurt",
    "cost": "cost",
    "let": "let",
    "shut": "shut",
    "sang": "sing",
    "sung": "sing",
    "drank": "drink",
    "drunk": "drink",
    "flew": "fly",
    "flown": "fly",
    "threw": "throw",
    "thrown": "throw",
    "wore": "wear",
    "worn": "wear",
    "rode": "ride",
    "ridden": "ride",
    "rose": "rise",
    "risen": "rise",
    "hid": "hide",
    "hidden": "hide",
    "struck": "strike",
    "stuck": "stick",
    "lifted": "lift",
    "would": "will",
    "could": "can",
    "might": "may",
    "children": "child",
    "people": "person",
    "men": "man",
    "women": "woman",
    "feet": "foot",
    "teeth": "tooth",
    "mice": "mouse",
    "geese": "goose",
    "better": "good",
    "best": "good",
    "worse": "bad",
    "worst": "bad",
    "more": "much",
    "most": "much",
    "less": "little",
    "least": "little",
    "farther": "far",
    "further": "far",
    "studies": "study",
    "studied": "study",
    "tries": "try",
    "tried": "try",
    "carries": "carry",
    "carried": "carry",
    "worries": "worry",
    "worried": "worry",
    "applies": "apply",
    "applied": "apply",
    "replies": "reply",
    "replied": "reply",
    "copies": "copy",
    "copied": "copy",
    "hurries": "hurry",
    "hurried": "hurry",
    "stopped": "stop",
    "stopping": "stop",
    "planned": "plan",
    "planning": "plan",
    "dropped": "drop",
    "dropping": "drop",
    "preferred": "prefer",
    "preferring": "prefer",
    "occurred": "occur",
    "occurring": "occur",
    "submitted": "submit",
    "submitting": "submit",
    "controlled": "control",
    "controlling": "control",
    "developed": "develop",
    "received": "receive",
    "improved": "improve",
    "increased": "increase",
    "reduced": "reduce",
    "required": "require",
    "analyzed": "analyze",
    "organized": "organize",
    "memorized": "memorize",
    "decided": "decide",
    "described": "describe",
    "compared": "compare",
    "prepared": "prepare",
    "shared": "share",
    "changed": "change",
    "moved": "move",
    "lived": "live",
    "loved": "love",
    "used": "use",
    "hoped": "hope",
    "saved": "save",
    "solved": "solve",
    "achieved": "achieve",
    "believed": "believe",
    "arrived": "arrive",
    "created": "create",
    "provided": "provide",
    "produced": "produce",
    "noticed": "notice",
    "practiced": "practice",
    "managed": "manage",
    "encouraged": "encourage",
    "completed": "complete",
    "continued": "continue",
    "discussed": "discuss",
    "finished": "finish",
    "opened": "open",
    "closed": "close",
    "agreed": "agree",
    "argued": "argue",
    "caused": "cause",
    "chose": "choose",
    "raised": "raise",
    "based": "base",
    "faced": "face",
    "focused": "focus",
    "published": "publish",
    "established": "establish",
    "finished": "finish",
}

PROPER_NOUNS: Set[str] = {
    "maria",
    "lucas",
    "ana",
    "joao",
    "pedro",
    "clara",
    "sofia",
    "carlos",
    "paul",
    "john",
    "mary",
    "anna",
    "david",
    "mark",
    "lisa",
    "sarah",
    "tom",
    "kate",
    "ben",
    "emma",
    "dr",
    "mr",
    "mrs",
    "ms",
    "london",
    "paris",
    "tokyo",
    "brazil",
    "canada",
    "toronto",
    "boston",
    "chicago",
    "english",
    "portuguese",
    "spanish",
    "toefl",
    "ibt",
    "cefr",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "january",
    "february",
    "march",
    "april",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
}

NON_STRIP_S = {
    "is",
    "was",
    "has",
    "his",
    "this",
    "thus",
    "us",
    "as",
    "yes",
    "bus",
    "gas",
    "plus",
    "minus",
    "class",
    "glass",
    "pass",
    "mass",
    "less",
    "boss",
    "loss",
    "across",
    "process",
    "success",
    "access",
    "discuss",
    "focus",
    "campus",
    "status",
    "series",
    "news",
    "always",
    "sometimes",
    "perhaps",
    "towards",
    "besides",
    "its",
    "ours",
    "yours",
    "theirs",
    "hers",
    "towards",
    "analysis",
    "thesis",
    "basis",
    "crisis",
    "stress",
    "address",
    "progress",
    "express",
    "unless",
    "guess",
    "miss",
    "across",
    "previous",
    "various",
    "obvious",
    "serious",
    "continuous",
    "famous",
    "nervous",
    "anxious",
    "curious",
    "generous",
    "dangerous",
    "numerous",
    "ambitious",
    "delicious",
}

KEEP_E_SUFFIXES = {
    "mak",
    "writ",
    "liv",
    "lov",
    "mov",
    "chang",
    "us",
    "hop",
    "sav",
    "solv",
    "hav",
    "giv",
    "tak",
    "com",
    "driv",
    "rid",
    "hid",
    "decid",
    "provid",
    "produc",
    "creat",
    "improv",
    "increas",
    "reduc",
    "requir",
    "prepar",
    "compar",
    "describ",
    "analyz",
    "organiz",
    "practic",
    "notic",
    "manag",
    "encourag",
    "complet",
    "continu",
    "receiv",
    "believ",
    "achiev",
    "arriv",
    "shar",
    "car",
    "clos",
    "danc",
    "leav",
    "choos",
    "rais",
    "bas",
    "fac",
    "caus",
    "argu",
    "smil",
    "invit",
    "explod",
    "examin",
    "explor",
    "includ",
    "involv",
    "observ",
    "serv",
    "reserv",
    "wast",
    "tast",
    "guid",
    "divid",
    "graduat",
    "participat",
    "communicat",
    "evaluat",
    "concentrat",
    "illustrat",
    "demonstrat",
    "celebrat",
    "cooperat",
    "indicat",
    "estimat",
    "investigat",
    "introduc",
    "relat",
    "stat",
    "creat",
    "locat",
    "operat",
    "translat",
}

PRESERVE_ING_WORDS = {
    "thing",
    "something",
    "anything",
    "nothing",
    "everything",
    "morning",
    "evening",
    "spring",
    "king",
    "ring",
    "sing",
    "bring",
    "during",
    "building",
    "meeting",
    "meaning",
    "feeling",
    "reading",
    "writing",
    "speaking",
    "listening",
    "learning",
    "teaching",
    "training",
    "planning",
    "spelling",
    "warning",
    "opening",
    "ending",
    "boring",
    "interesting",
    "exciting",
    "amazing",
    "surprising",
    "confusing",
    "fascinating",
    "missing",
    "willing",
}

PRESERVE_ED_WORDS = {
    "bed",
    "red",
    "need",
    "feed",
    "seed",
    "speed",
    "indeed",
    "hundred",
    "tired",
    "bored",
    "excited",
    "interested",
    "surprised",
    "confused",
    "worried",
    "married",
    "crowded",
    "limited",
    "detailed",
    "advanced",
    "related",
    "required",
    "expected",
    "united",
    "qualified",
}

CONSONANTS = set("bcdfghjklmnpqrstvwxyz")


def _strip_regular_inflection(word: str) -> str:
    if len(word) <= 3:
        return word

    # Plural / 3rd person -ies -> -y
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"

    # -es after sibilants or o
    if word.endswith(("ches", "shes", "sses", "xes", "zes")) and len(word) > 4:
        return word[:-2]
    if word.endswith("oes") and len(word) > 4:
        return word[:-2]

    # Simple -s
    if word.endswith("s") and not word.endswith(("ss", "us", "is")) and word not in NON_STRIP_S:
        return word[:-1]

    # -ed past/participle
    if word.endswith("ed") and word not in PRESERVE_ED_WORDS and len(word) > 4:
        stem = word[:-2]
        if stem.endswith("i") and len(stem) > 2:
            return stem[:-1] + "y"
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] in CONSONANTS:
            return stem[:-1]
        if stem in KEEP_E_SUFFIXES:
            return stem + "e"
        return stem

    # -ing progressive/gerund
    if word.endswith("ing") and word not in PRESERVE_ING_WORDS and len(word) > 5:
        stem = word[:-3]
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] in CONSONANTS:
            return stem[:-1]
        if stem in KEEP_E_SUFFIXES:
            return stem + "e"
        # Heuristic CVCe: e.g. making -> make, writing -> write
        if (
            len(stem) >= 3
            and stem[-1] in CONSONANTS
            and stem[-2] in "aeiou"
            and stem[-3] in CONSONANTS
            and stem not in {"work", "walk", "talk", "wait", "read", "need", "help", "look", "book", "cook", "seem", "feel", "keep", "meet", "find", "mind", "hold", "call", "fall", "tell", "sell", "send", "lend", "spend", "build", "turn", "learn", "start", "watch", "teach", "reach", "check", "clean", "open", "visit", "listen", "happen", "follow", "answer", "finish", "study", "carry", "enjoy", "stay", "play", "show", "grow", "know", "draw", "think", "drink", "bring", "sing", "speak", "break", "choose", "sleep", "mean", "hear", "wear", "bear", "tear", "fear", "near", "clear", "stay"}
        ):
            if stem.endswith(("ak", "at", "av", "ic", "id", "ig", "ik", "il", "im", "in", "ip", "it", "iv", "iz", "oc", "od", "ok", "ol", "om", "on", "op", "ot", "ov", "oz", "uc", "ud", "ug", "uk", "ul", "um", "un", "up", "ut", "uv", "uz")):
                return stem + "e"
        return stem

    return word


def lemmatize(word: str) -> str:
    """Return the normalized base lemma for an English word token."""
    cleaned = word.strip().lower()
    if not cleaned:
        return ""
    if cleaned.endswith("'s") and cleaned not in CONTRACTIONS:
        cleaned = cleaned[:-2]
    if cleaned in IRREGULAR_LEMMAS:
        return IRREGULAR_LEMMAS[cleaned]
    return _strip_regular_inflection(cleaned)


def expand_to_lemmas(word: str) -> List[str]:
    """Expand contractions to constituent lemmas, otherwise return single lemma."""
    low = word.strip().lower()
    if low in CONTRACTIONS:
        return list(CONTRACTIONS[low])
    lemma = lemmatize(low)
    return [lemma] if lemma else []


def is_proper_noun_token(word: str, is_sentence_start: bool) -> bool:
    """Return True for known proper nouns, days, months, acronyms, or mid-sentence capitalized names."""
    low = word.lower()
    if low in PROPER_NOUNS:
        return True
    if word.isupper() and len(word) >= 2 and word != "I":
        return True
    if not is_sentence_start and word[0].isupper() and word.isalpha() and low != "i":
        return True
    return False


def tokenize_text(text: str) -> List[TokenAnalysis]:
    """Tokenize English text preserving all whitespace and punctuation for UI rendering."""
    tokens: List[TokenAnalysis] = []
    at_sentence_start = True

    for match in TOKEN_PATTERN.finditer(text):
        raw = match.group(0)
        if raw[0].isalpha():
            proper = is_proper_noun_token(raw, is_sentence_start=at_sentence_start)
            lemmas = [] if proper else expand_to_lemmas(raw)
            primary_lemma = raw.lower() if proper else (lemmas[0] if lemmas else raw.lower())
            tokens.append(
                TokenAnalysis(
                    text=raw,
                    is_word=True,
                    lemma=primary_lemma,
                    lemmas=lemmas,
                    is_proper_noun=proper,
                )
            )
            at_sentence_start = False
        else:
            tokens.append(TokenAnalysis(text=raw, is_word=False))
            if any(ch in raw for ch in ".!?"):
                at_sentence_start = True

    return tokens


def analyze_sentence(
    text: str,
    known_words: Set[str],
    translations: Optional[Dict[str, str]] = None,
) -> SentenceAnalysis:
    """Analyze a sentence strictly against the learner's known lemma set (i+1 rule)."""
    normalized_known = {lemmatize(w) if " " not in w else w.lower() for w in known_words}
    # Always preserve literal lowercase known entries too
    normalized_known.update(w.strip().lower() for w in known_words if w.strip())
    # Pronouns/single-letter "i" and "a" normalization safety
    trans = translations or {}

    tokens = tokenize_text(text)
    unknown_lemmas: List[str] = []
    seen_unknown: Set[str] = set()

    for tok in tokens:
        if not tok.is_word:
            continue
        if tok.is_proper_noun:
            tok.is_known = True
            tok.is_i_plus_1 = False
            continue

        tok_unknown = [lm for lm in tok.lemmas if lm and lm not in normalized_known]
        if tok_unknown:
            tok.is_known = False
            tok.lemma = tok_unknown[0]
            for lm in tok_unknown:
                if lm not in seen_unknown:
                    seen_unknown.add(lm)
                    unknown_lemmas.append(lm)
        else:
            tok.is_known = True

        if tok.lemma and tok.lemma in trans:
            tok.pt_meaning = trans[tok.lemma]

    unknown_count = len(unknown_lemmas)
    if unknown_count == 0:
        status = "review"
        is_i_plus_1 = False
        is_valid = True
        new_word = None
    elif unknown_count == 1:
        status = "i_plus_1"
        is_i_plus_1 = True
        is_valid = True
        new_word = unknown_lemmas[0]
        for tok in tokens:
            if tok.is_word and not tok.is_known and new_word in tok.lemmas:
                tok.is_i_plus_1 = True
    else:
        status = "too_hard"
        is_i_plus_1 = False
        is_valid = False
        new_word = None

    return SentenceAnalysis(
        text=text,
        tokens=tokens,
        unknown_lemmas=unknown_lemmas,
        unknown_count=unknown_count,
        status=status,
        is_i_plus_1=is_i_plus_1,
        is_valid_input=is_valid,
        new_word=new_word,
    )
