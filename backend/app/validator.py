"""Deterministic checks on a generated clue set. No LLM is involved here: every rule is
plain string logic, so it is fast, testable, and can't be talked out of its decision.

Rules (DECISIONS_LOG D10/D11):
  count      exactly 10 clues
  length     each clue 15-160 characters and at most 30 words
  evidence   each evidence quote is >= 4 words and appears in the plot (after normalising
             case, accents, punctuation and whitespace) -> the clue is grounded
  title      no clue contains a distinctive title word (stemmed: "idiots" ~ "idiot")
  actor      actor names (TMDB credits) only in clue 10
  copy       no clue copies >= 6 consecutive words from the plot (copyright: own words)
  duplicate  no two clues are the same
Character names are allowed in any clue (unless they collide with a title word: title wins).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from pydantic import BaseModel

from .text import STOPWORDS, distinctive_words, is_latin, normalize, stem, tokens

N_CLUES = 10
MIN_CHARS, MAX_CHARS, MAX_WORDS = 15, 160, 30
MIN_EVIDENCE_WORDS = 4
COPY_NGRAM = 6
ACTOR_CHECK_CAST = 10  # top-billed cast whose names are checked


class Clue(BaseModel):
    text: str
    evidence: str


class ClueSet(BaseModel):
    clues: list[Clue]


# JSON schema sent to Groq's structured-output mode. Kept minimal (no minItems etc.) because
# strict mode supports only a subset of JSON Schema; the count is enforced below instead.
CLUESET_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "clues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "evidence": {"type": "string"}},
                "required": ["text", "evidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clues"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Violation:
    clue: int | None  # 1-based clue number, None for set-level problems
    code: str  # stable id for logs/evals: count, length, evidence, title, actor, copy, duplicate
    message: str

    def __str__(self) -> str:
        return f"clue {self.clue}: {self.message}" if self.clue else self.message


@dataclass
class NameRules:
    title_words: set[str]  # stemmed distinctive title words
    actor_phrases: list[str]  # normalised full actor names
    actor_surnames: set[str]  # normalised surnames, minus ones that are also character names

    @classmethod
    def build(cls, title: str, original_title: str, cast: list[tuple[str, str]]) -> "NameRules":
        words = distinctive_words(title)
        if original_title and is_latin(original_title):
            words |= distinctive_words(original_title)
        character_tokens = {t for _, character in cast for t in tokens(character)}
        phrases, surnames = [], set()
        for actor, _ in cast[:ACTOR_CHECK_CAST]:
            parts = tokens(actor)
            if not parts:
                continue
            phrases.append(" ".join(parts))
            last = parts[-1]
            # A surname that is also part of a character name (e.g. "Khan" for an actor who
            # plays "Kabir Khan") is allowed, because character names are allowed.
            if len(parts) > 1 and len(last) >= 4 and last not in STOPWORDS and last not in character_tokens:
                surnames.add(last)
        return cls({stem(w) for w in words}, phrases, surnames)

    def banned_title_words(self) -> list[str]:
        return sorted(self.title_words)


def _contains_phrase(haystack_tokens: list[str], phrase: str) -> bool:
    return f" {phrase} " in f" {' '.join(haystack_tokens)} "


def _ngrams(words: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def plot_sentences(plot: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", plot) if s.strip()]


def closest_sentence(quote: str, sentences: list[str]) -> str | None:
    """The plot sentence most similar to a failed quote. Shown to the model in the repair
    prompt so it can copy the real text instead of guessing again."""
    # Score = share of the quote's words found, in order, in the sentence. Word-level on
    # purpose: character-level similarity rates unrelated text at ~0.4.
    q = tokens(quote)
    if not q:
        return None
    best, best_score = None, 0.0
    for s in sentences:
        matched = sum(b.size for b in SequenceMatcher(None, q, tokens(s), autojunk=False).get_matching_blocks())
        score = matched / len(q)
        if score > best_score:
            best, best_score = s, score
    return best if best_score >= 0.5 else None


_ELLIPSIS = re.compile(r"\.\.\.+|…")
ELIDED_FRAGMENT_MIN_WORDS = 3
ELIDED_MAX_GAP_WORDS = 60


def evidence_in_plot(evidence: str, plot_norm: str) -> bool:
    """True if the quote appears in the plot. A quote shortened with "..." passes only if
    every fragment (>= 3 words) appears in order, each within 60 words of the previous one.
    That is still an exact quote, just elided (DECISIONS_LOG D11)."""
    fragments = [normalize(f) for f in _ELLIPSIS.split(evidence)]
    fragments = [f for f in fragments if f]
    if not fragments:
        return False
    if len(fragments) == 1:
        return f" {fragments[0]} " in plot_norm
    if any(len(f.split()) < ELIDED_FRAGMENT_MIN_WORDS for f in fragments):
        return False
    pos = plot_norm.find(f" {fragments[0]} ")
    if pos < 0:
        return False
    end = pos + len(fragments[0]) + 1
    for frag in fragments[1:]:
        nxt = plot_norm.find(f" {frag} ", end - 1)
        if nxt < 0 or len(plot_norm[end:nxt].split()) > ELIDED_MAX_GAP_WORDS:
            return False
        end = nxt + len(frag) + 1
    return True


def validate(clue_set: ClueSet, plot: str, rules: NameRules) -> list[Violation]:
    out: list[Violation] = []
    clues = clue_set.clues
    if len(clues) != N_CLUES:
        out.append(Violation(None, "count", f"expected exactly {N_CLUES} clues, got {len(clues)}"))

    plot_norm = f" {normalize(plot)} "
    plot_ngrams = _ngrams(plot_norm.split(), COPY_NGRAM)
    sentences = plot_sentences(plot)
    seen: set[str] = set()

    for i, clue in enumerate(clues, start=1):
        text = clue.text.strip()
        words = tokens(text)

        if not (MIN_CHARS <= len(text) <= MAX_CHARS) or len(text.split()) > MAX_WORDS:
            out.append(Violation(i, "length", f"must be {MIN_CHARS}-{MAX_CHARS} characters and at most {MAX_WORDS} words (has {len(text)} chars)"))

        ev = normalize(clue.evidence)
        if len(ev.split()) < MIN_EVIDENCE_WORDS:
            out.append(Violation(i, "evidence", f"evidence must be an exact quote of at least {MIN_EVIDENCE_WORDS} words from the plot"))
        elif not evidence_in_plot(clue.evidence, plot_norm):
            near = closest_sentence(clue.evidence, sentences)
            hint = f" The closest plot sentence is: \"{near}\". Copy words from it exactly." if near else ""
            out.append(Violation(i, "evidence", f"evidence is not an exact quote from the plot: \"{clue.evidence[:100]}\".{hint}"))

        leaked = sorted({w for w in words if stem(w) in rules.title_words})
        if leaked:
            out.append(Violation(i, "title", f"uses a word from the movie title: {', '.join(leaked)}"))

        if i < N_CLUES:
            actors = [p for p in rules.actor_phrases if _contains_phrase(words, p)]
            actors += sorted(w for w in set(words) & rules.actor_surnames if not any(w in p for p in actors))
            if actors:
                out.append(Violation(i, "actor", f"names an actor ({', '.join(actors)}); actor names are only allowed in clue {N_CLUES}"))

        if _ngrams(words, COPY_NGRAM) & plot_ngrams:
            out.append(Violation(i, "copy", f"copies {COPY_NGRAM}+ consecutive words from the plot; use your own words"))

        key = " ".join(words)
        if key in seen:
            out.append(Violation(i, "duplicate", "repeats an earlier clue"))
        seen.add(key)

    return out
