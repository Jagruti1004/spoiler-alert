"""Clue generation: one LLM call per round (+ at most one repair retry).

Flow:
  1. Build the prompt: rules + title/year/cast (so the model knows what to avoid) + the
     banned title words + the plot text.
  2. Ask for structured JSON (Groq json_schema strict mode) -> parse with Pydantic.
  3. Run the deterministic validator (app/validator.py).
  4. If anything fails, send the model its own reply plus the exact error list and ask for
     a corrected set. If that fails too, raise CluesRejected and the caller picks another
     movie.

Quota: if a model's free quota is exhausted we move to the next free model in
`clue_model_fallbacks`. If every free model is exhausted, QuotaExhausted propagates and the
API shows "the clue writer is resting". There is no paid model anywhere.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from pydantic import ValidationError

from .config import Settings
from .llm.providers import Provider, QuotaExhausted
from .tmdb import MovieMeta
from .validator import (
    CLUESET_JSON_SCHEMA,
    MAX_CHARS,
    MAX_WORDS,
    N_CLUES,
    ClueSet,
    NameRules,
    Violation,
    validate,
)

log = logging.getLogger(__name__)

SYSTEM_PROMPT = f"""You write clues for "Spoiler Alert", a game where players guess a movie from {N_CLUES} clues revealed one at a time.

TONE: "movies explained badly". Playful, cheeky, deadpan understatement. But every clue must be TRUE according to the PLOT text you are given. Funny framing is welcome; invented facts are not.

DIFFICULTY LADDER (clue 1 = vaguest, clue {N_CLUES} = most specific). Players must NOT be able to guess from clues 1-2, and a fan should get it by about clue 8.
First, silently identify the movie's 2-3 most famous HOOKS (the thing everyone remembers: the bear attack, the sinking ship, the gardener's-son twist). HOOKS may only appear in clues 7-{N_CLUES}.
- Clues 1-3: abstract, horoscope-vague. A relationship, a feeling or a universal situation that could describe dozens of movies. No setting, no profession, no hook. Good: "Someone makes a promise and takes it far too seriously." Bad: "A trapper is mauled by a bear."
- Clues 4-6: setting and mid-story events, described without names and without hooks.
- Clues 7-9: hooks, memorable scenes, relationships and twists. Character names are allowed.
- Clue {N_CLUES}: the giveaway. Name the lead actor AND the most iconic detail, so anyone who has seen the movie gets it.

HARD RULES (your output is checked automatically):
1. Exactly {N_CLUES} clues, in difficulty order.
2. Every clue has "evidence": an EXACT, contiguous quote copied character-for-character from the PLOT (5-30 words) that proves the clue is true. Do not paraphrase, shorten, use "..." or fix anything inside the quote. Copy from inside ONE sentence, and do not swap pronouns for names ("He befriends" stays "He befriends").
3. Never use the movie title or any BANNED WORD, in any form (plural included), in any clue. This applies even when a character's name contains a banned word.
4. Character names are allowed in any clue, but they make guessing easy, so save them for clues 7-{N_CLUES}.
5. Actor names may appear ONLY in clue {N_CLUES}.
6. Use your own words. Never copy 6 or more consecutive words from the plot into a clue's text.
7. Each clue is one sentence of at most {MAX_WORDS} words and {MAX_CHARS} characters.
8. Never state the year or the release decade.

FORMAT EXAMPLE (an invented movie, for shape only):
{{"clues": [{{"text": "Someone has a very, very bad day at the office.", "evidence": "Maya is fired on the morning of her promotion party"}}, ...]}}"""


def build_user_prompt(meta: MovieMeta, plot: str, rules: NameRules) -> str:
    cast = "\n".join(f"- {c.name} as {c.character or 'unknown'}" for c in meta.cast[:10]) or "- (unknown)"
    banned = ", ".join(rules.banned_title_words()) or "(none besides the title itself)"
    return (
        f"TITLE: {meta.title}"
        + (f" (original title: {meta.original_title})" if meta.original_title and meta.original_title != meta.title else "")
        + f"\nYEAR: {meta.year or 'unknown'}\n"
        f"CAST (actor as character):\n{cast}\n"
        f"BANNED WORDS: {banned}\n\n"
        f"PLOT:\n{plot}\n\n"
        f"Write the {N_CLUES} clues as JSON."
    )


def repair_prompt(violations: list[Violation]) -> str:
    lines = "\n".join(f"- {v}" for v in violations)
    return (
        "Your clues failed these automatic checks:\n"
        f"{lines}\n\n"
        f"Return all {N_CLUES} clues again as JSON with every problem fixed. Keep the clues that "
        "passed. Remember: evidence must be copied exactly from the PLOT."
    )


def parse(reply: str) -> tuple[ClueSet | None, list[Violation]]:
    try:
        return ClueSet.model_validate(json.loads(reply)), []
    except (json.JSONDecodeError, ValidationError) as e:
        return None, [Violation(None, "bad_json", f"reply was not valid JSON in the required shape ({type(e).__name__})")]


def model_extra(model: str) -> dict:
    # gpt-oss models are reasoning models; reasoning tokens count against the 8K TPM free
    # limit, so keep reasoning short (see DECISIONS_LOG D9).
    return {"reasoning_effort": "low"} if model.startswith("openai/gpt-oss") else {}


@dataclass
class GeneratedClues:
    clues: ClueSet
    model: str
    attempts: int  # 1 = passed first time, 2 = passed after repair
    failures: list[Violation] = field(default_factory=list)  # violations from attempt 1, if any
    seconds: float = 0.0


class CluesRejected(RuntimeError):
    def __init__(self, failures: list[list[Violation]], model: str):
        super().__init__(f"clues failed validation twice: {[str(v) for v in failures[-1]][:5]}")
        self.failures = failures
        self.model = model


def route_models(provider: Provider, models: list[str], est_tokens: int) -> list[str]:
    """Free models with spare per-minute capacity first (in preference order), then the rest.
    So a busy primary model doesn't make the player wait while the other free model idles."""
    ready = [m for m in models if provider.has_capacity(m, est_tokens)]
    return ready + [m for m in models if m not in ready]


async def _complete_with_fallback(provider: Provider, settings: Settings, messages: list[dict], models: list[str]) -> tuple[str, str]:
    """Try free models (routed by capacity) until one has quota. Returns (reply, model)."""
    est = sum(len(m["content"]) for m in messages) // 4 + settings.clue_max_tokens
    shortest_wait: float | None = None
    for model in route_models(provider, models, est):
        try:
            reply = await provider.complete(
                messages, model=model, temperature=settings.clue_temperature,
                json_schema=CLUESET_JSON_SCHEMA, max_tokens=settings.clue_max_tokens, extra=model_extra(model),
            )
            return reply, model
        except QuotaExhausted as e:
            log.warning("llm_quota_exhausted", extra={"model": model, "retry_after": e.retry_after})
            shortest_wait = e.retry_after if shortest_wait is None else min(shortest_wait, e.retry_after)
    raise QuotaExhausted("all free clue models are out of quota", shortest_wait or 3600.0)


async def generate_clues(provider: Provider, settings: Settings, meta: MovieMeta, plot: str) -> GeneratedClues:
    started = time.monotonic()
    rules = NameRules.build(meta.title, meta.original_title, [(c.name, c.character) for c in meta.cast])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(meta, plot, rules)},
    ]
    models = [settings.clue_model, *settings.clue_model_fallbacks]
    all_failures: list[list[Violation]] = []

    for attempt in (1, 2):
        reply, model = await _complete_with_fallback(provider, settings, messages, models)
        # prefer the model that answered for the repair turn (capacity routing may still
        # switch to the other free model if this one's per-minute budget is now used up)
        models = [model, *[m for m in models if m != model]]
        clue_set, violations = parse(reply)
        if clue_set is not None:
            violations = validate(clue_set, plot, rules)
        if not violations:
            return GeneratedClues(
                clues=clue_set, model=model, attempts=attempt,
                failures=all_failures[0] if all_failures else [],
                seconds=round(time.monotonic() - started, 2),
            )
        all_failures.append(violations)
        log.info(
            "clues_failed_validation",
            extra={"tmdb_id": meta.tmdb_id, "attempt": attempt, "model": model,
                   "codes": sorted({v.code for v in violations}), "count": len(violations)},
        )
        messages = [*messages, {"role": "assistant", "content": reply}, {"role": "user", "content": repair_prompt(violations)}]

    raise CluesRejected(all_failures, model)
