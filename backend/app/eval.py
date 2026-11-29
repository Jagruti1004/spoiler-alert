"""Offline evaluation of clue generation. Run by hand, never during gameplay.

    uv run spoiler-eval --n 30            # ~30-45 min on free-tier rate limits

For ~N movies spread evenly over (decade x language) it measures:
  1. Validation: pass on first try / pass after repair / rejected, and failure reasons.
  2. Name leaks: how often attempt 1 used a title word or an actor name in clues 1-9
     (the final clues can't leak: the validator blocks them; we re-check anyway).
  3. Difficulty ordering: a separate GUESSER model (different family from the clue writer)
     sees clues one at a time, with the same info a player has (decade + language) and its
     own previous wrong guesses, and we record the first clue where it is right. Its guess is
     resolved to a TMDB id via search, the same way a player's guess is checked.
     A "good" round is not solved at clue 1-2 and is solved by clue 8.
  4. Support: an LLM judge labels each (clue, evidence) pair supported / partial /
     unsupported, to estimate how often a clue claims more than its quote proves.

Writes docs/EVAL_REPORT.md and the raw run to backend/eval_runs/<timestamp>.json
(gitignored: it contains Wikipedia evidence quotes).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .clues import CluesRejected, generate_clues
from .config import BACKEND_DIR, DECADES, get_settings
from .http import UpstreamError
from .llm.providers import GroqProvider, Provider, QuotaExhausted
from .logging_setup import setup_logging
from .text import normalize
from .tmdb import MovieMeta, TmdbClient
from .validator import ClueSet, NameRules, validate
from .wikipedia import WikipediaClient

GUESSER_MODEL = "qwen/qwen3.8-27b"
JUDGE_MODEL = "qwen/qwen3.8-27b"
LANG_NAME = {"en": "English-language", "hi": "Hindi-language"}

# Three ranked guesses: in run 1 a single-guess guesser kept repeating a guess it had been
# told was wrong (DECISIONS_LOG B8). We take its best guess that isn't already ruled out.
GUESS_SCHEMA = {
    "type": "object",
    "properties": {"guesses": {"type": "array", "items": {
        "type": "object",
        "properties": {"title": {"type": "string"}, "year": {"type": "integer"}},
        "required": ["title", "year"],
        "additionalProperties": False,
    }}},
    "required": ["guesses"],
    "additionalProperties": False,
}
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"labels": {"type": "array", "items": {"type": "string", "enum": ["supported", "partial", "unsupported"]}}},
    "required": ["labels"],
    "additionalProperties": False,
}


@dataclass
class MovieResult:
    tmdb_id: int
    title: str
    year: int | None
    language: str
    decade: str
    status: str  # ok | rejected | no_plot | short_plot | error
    plot_words: int = 0
    model: str | None = None
    attempts: int | None = None
    seconds: float | None = None
    first_failure_codes: list[str] = field(default_factory=list)
    final_failure_codes: list[str] = field(default_factory=list)
    final_violations: int = 0  # should always be 0
    clues: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    solved_at: int | None = None
    guesses: list[str] = field(default_factory=list)
    support: list[str] = field(default_factory=list)


async def guess_clue_by_clue(provider: Provider, tmdb: TmdbClient, m: MovieMeta, decade: str, clues: list[str]) -> tuple[int | None, list[str]]:
    wrong: list[str] = []
    for k in range(1, len(clues) + 1):
        shown = "\n".join(f"{i}. {c}" for i, c in enumerate(clues[:k], start=1))
        not_these = f"\nIt is NOT any of these (already guessed wrong): {'; '.join(wrong)}." if wrong else ""
        messages = [
            {"role": "system", "content": "You are playing a movie guessing game. Always commit to your single best guess, even when unsure."},
            {"role": "user", "content": f"The movie is a {LANG_NAME[m.language]} film from the {decade}.{not_these}\nClues so far:\n{shown}\n\nReply with JSON: your 3 best guesses (title and release year), most likely first."},
        ]
        reply = await provider.complete(messages, GUESSER_MODEL, 0.2, json_schema=GUESS_SCHEMA, max_tokens=1200)
        try:
            options = [(str(g["title"]), int(g["year"])) for g in json.loads(reply)["guesses"]]
        except (ValueError, KeyError, TypeError):
            wrong.append("(invalid reply)")
            continue
        ruled_out = {normalize(w.rsplit(" (", 1)[0]) for w in wrong}
        fresh = [o for o in options if normalize(o[0]) not in ruled_out]
        if not fresh:
            wrong.append("(only repeated guesses)")
            continue
        title, year = fresh[0]
        label = f"{title} ({year})"
        if await is_same_movie(tmdb, m, title, year):
            return k, wrong + [label + " ✓"]
        wrong.append(label)
    return None, wrong


async def is_same_movie(tmdb: TmdbClient, m: MovieMeta, title: str, year: int) -> bool:
    """Resolve the guess to a TMDB id (like the game does), with a title-equality backstop
    for when search ranks a same-named film first."""
    if normalize(title) in {normalize(m.title), normalize(m.original_title)}:
        return True
    results = (await tmdb.search(title))["results"]
    near_year = [r for r in results if r["year"] and abs(r["year"] - year) <= 1]
    pick = (near_year or results or [None])[0]
    return bool(pick and pick["tmdb_id"] == m.tmdb_id)


async def judge_support(provider: Provider, clues: ClueSet) -> list[str]:
    pairs = "\n".join(f"{i}. CLAIM: {c.text}\n   QUOTE: {c.evidence}" for i, c in enumerate(clues.clues, start=1))
    messages = [
        {"role": "system", "content": "You check whether a short QUOTE proves a CLAIM. Ignore jokey tone. 'supported' = everything factual in the claim follows from the quote; 'partial' = some of it does, but the claim adds facts the quote doesn't contain; 'unsupported' = the quote doesn't back the claim."},
        {"role": "user", "content": f"{pairs}\n\nReturn JSON with one label per pair, in order."},
    ]
    reply = await provider.complete(messages, JUDGE_MODEL, 0.0, json_schema=JUDGE_SCHEMA, max_tokens=1500)
    try:
        labels = json.loads(reply)["labels"]
        return labels if len(labels) == len(clues.clues) else []
    except (ValueError, KeyError):
        return []


async def evaluate_movie(provider, tmdb, wiki, settings, language: str, decade: str, exclude: set[int], rng) -> MovieResult | None:
    cand = await tmdb.random_candidate(language, decade, exclude)
    if cand is None:
        return None
    exclude.add(cand["id"])
    m = await tmdb.details(cand["id"])
    res = MovieResult(m.tmdb_id, m.title, m.year, language, decade, status="ok")
    plot = await wiki.plot(m.title, m.year, m.wikidata_id)
    if plot is None:
        res.status = "no_plot"
        return res
    res.plot_words = plot.words
    if plot.words < settings.min_plot_words:
        res.status = "short_plot"
        return res
    try:
        g = await generate_clues(provider, settings, m, plot.text)
    except CluesRejected as e:
        res.status, res.model = "rejected", e.model
        res.first_failure_codes = sorted({v.code for v in e.failures[0]})
        res.final_failure_codes = sorted({v.code for v in e.failures[-1]})
        return res
    res.model, res.attempts, res.seconds = g.model, g.attempts, g.seconds
    res.first_failure_codes = sorted({v.code for v in g.failures})
    rules = NameRules.build(m.title, m.original_title, [(c.name, c.character) for c in m.cast])
    res.final_violations = len(validate(g.clues, plot.text, rules))
    res.clues = [c.text for c in g.clues.clues]
    res.evidence = [c.evidence for c in g.clues.clues]
    res.solved_at, res.guesses = await guess_clue_by_clue(provider, tmdb, m, decade, res.clues)
    res.support = await judge_support(provider, g.clues)
    return res


def plan(n: int, rng: random.Random) -> list[tuple[str, str]]:
    combos = [(lang, dec) for dec in DECADES for lang in ("en", "hi")]
    out = [combos[i % len(combos)] for i in range(n)]
    rng.shuffle(out)
    return out


# ------------------------------------------------------------------ report


def pct(a: int, b: int) -> str:
    return f"{(100 * a / b):.0f}%" if b else "n/a"


def write_report(results: list[MovieResult], path: Path, meta: dict) -> None:
    usable = [r for r in results if r.status in ("ok", "rejected")]
    ok = [r for r in results if r.status == "ok"]
    first_try = [r for r in ok if r.attempts == 1]
    repaired = [r for r in ok if r.attempts == 2]
    rejected = [r for r in results if r.status == "rejected"]
    skipped = Counter(r.status for r in results if r.status in ("no_plot", "short_plot", "error"))
    first_codes = Counter(c for r in usable for c in r.first_failure_codes)
    attempt1_fail = [r for r in usable if r.first_failure_codes]
    leak_title = sum(1 for r in usable if "title" in r.first_failure_codes)
    leak_actor = sum(1 for r in usable if "actor" in r.first_failure_codes)
    solved = [r for r in ok if r.solved_at]
    too_easy = [r for r in ok if r.solved_at and r.solved_at <= 2]
    good = [r for r in ok if r.solved_at and 3 <= r.solved_at <= 8]
    late = [r for r in ok if r.solved_at and r.solved_at > 8]
    unsolved = [r for r in ok if not r.solved_at]
    dist = Counter(r.solved_at for r in solved)
    labels = Counter(l for r in ok for l in r.support)
    n_labels = sum(labels.values())
    secs = sorted(r.seconds for r in ok if r.seconds is not None)
    models = Counter(r.model for r in ok)

    def by_lang(lang: str) -> str:
        rs = [r for r in ok if r.language == lang]
        g = [r for r in rs if r.solved_at and 3 <= r.solved_at <= 8]
        s = [r.solved_at for r in rs if r.solved_at]
        mean = f"{statistics.mean(s):.1f}" if s else "n/a"
        return f"| {LANG_NAME[lang].split('-')[0]} | {len(rs)} | {pct(sum(1 for r in rs if r.attempts == 1), len(rs))} | {pct(len(g), len(rs))} | {mean} | {pct(sum(1 for r in rs if not r.solved_at), len(rs))} |"

    lines = [
        "# Eval report: Spoiler Alert clue generation",
        "",
        f"Run: {meta['started']} · {meta['minutes']:.0f} min · seed {meta['seed']} · clue writer `{meta['clue_model']}` (fallback `{', '.join(meta['fallbacks'])}`) · guesser and judge `{GUESSER_MODEL}`.",
        f"Movies sampled: **{len(results)}** across 4 decades × Hindi/English. Usable (had a long-enough plot): **{len(usable)}**." + (f" Stopped early: {meta['stopped']}." if meta.get("stopped") else ""),
        "",
        "Reproduce: `cd backend && uv run spoiler-eval --n 30 --seed " + str(meta["seed"]) + "`. Raw output (with evidence quotes) is written to `backend/eval_runs/` and not committed.",
        "",
        "## 1. Validation",
        "",
        "| Outcome | Movies | Share of usable |",
        "|---|---|---|",
        f"| Passed on first try | {len(first_try)} | {pct(len(first_try), len(usable))} |",
        f"| Passed after one repair retry | {len(repaired)} | {pct(len(repaired), len(usable))} |",
        f"| Rejected twice → another movie would be picked | {len(rejected)} | {pct(len(rejected), len(usable))} |",
        "",
        f"Skipped before generation: {dict(skipped) or 'none'} (no Wikipedia plot, or plot under the minimum length).",
        "",
        f"Failure reasons on attempt 1 (movies affected, out of {len(attempt1_fail)} that failed attempt 1):",
        "",
        "| Code | Movies | Meaning |",
        "|---|---|---|",
    ]
    meanings = {"evidence": "a quote wasn't found in the plot", "title": "a title word in a clue", "actor": "an actor named before clue 10",
                "copy": "6+ words copied from the plot", "length": "clue too long/short", "count": "not exactly 10 clues",
                "duplicate": "repeated clue", "bad_json": "unparseable reply"}
    for code, n in first_codes.most_common():
        lines.append(f"| `{code}` | {n} | {meanings.get(code, '')} |")
    lines += [
        "",
        f"Final clue sets with any violation: **{sum(1 for r in ok if r.final_violations)}** (expected 0: the validator gates every round).",
        "",
        "## 2. Name leaks",
        "",
        f"- Title word in a clue on attempt 1: **{leak_title}/{len(usable)}** movies ({pct(leak_title, len(usable))}).",
        f"- Actor name in clues 1–9 on attempt 1: **{leak_actor}/{len(usable)}** movies ({pct(leak_actor, len(usable))}).",
        "- Leaks that reached players: **0**, because a set with a leak is repaired or discarded.",
        "",
        "## 3. Difficulty ordering (guesser model)",
        "",
        f"Solved at clue 1–2 (**too easy**): **{len(too_easy)}/{len(ok)}** ({pct(len(too_easy), len(ok))})  ",
        f"Solved at clue 3–8 (**good**): **{len(good)}/{len(ok)}** ({pct(len(good), len(ok))})  ",
        f"Solved at clue 9–10 (late): {len(late)}/{len(ok)} ({pct(len(late), len(ok))})  ",
        f"Never solved: {len(unsolved)}/{len(ok)} ({pct(len(unsolved), len(ok))})",
        "",
        "Clue at which the guesser first got it right:",
        "",
        "| Clue | " + " | ".join(str(i) for i in range(1, 11)) + " | never |",
        "|---|" + "---|" * 11,
        "| Movies | " + " | ".join(str(dist.get(i, 0)) for i in range(1, 11)) + f" | {len(unsolved)} |",
        "",
        "| Language | Movies | First-try pass | Good (3–8) | Mean solve clue | Never solved |",
        "|---|---|---|---|---|---|",
        by_lang("en"),
        by_lang("hi"),
        "",
        "## 4. Do clues stay within their evidence? (LLM judge)",
        "",
        f"Of {n_labels} clue/quote pairs: supported **{pct(labels['supported'], n_labels)}**, partial **{pct(labels['partial'], n_labels)}**, unsupported **{pct(labels['unsupported'], n_labels)}**.",
        "",
        "## 5. Cost and latency",
        "",
        f"- Generation time per movie (both attempts, incl. throttle waits): median **{statistics.median(secs):.1f}s**, max {max(secs):.1f}s." if secs else "- No timings.",
        f"- Model that produced the final clues: {dict(models)}.",
        "",
        "## 6. Limits of this eval",
        "",
        "- **Small sample** (≈30 movies, one run). Differences of a few percentage points are noise.",
        "- **The guesser is an LLM, not a person.** It knows films from training data and may be better at Hollywood than an average player, and worse or better at Bollywood. Treat solve clues as relative, not absolute.",
        "- **Title matching for the guesser** goes through TMDB search (± 1 year) plus an exact-title backstop, so a correct guess with an unusual spelling can be scored as wrong.",
        "- **The support judge is also an LLM** and can be wrong in both directions; it is a rough signal for D11's known limit, not ground truth.",
        "",
        "## 7. Per-movie results",
        "",
        "| Movie | Lang | Status | Attempts | First-try failures | Solved at | Support (S/P/U) |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        sup = Counter(r.support)
        sup_str = f"{sup['supported']}/{sup['partial']}/{sup['unsupported']}" if r.support else "–"
        lines.append(
            f"| {r.title} ({r.year}) | {r.language} | {r.status} | {r.attempts or '–'} | {', '.join(r.first_failure_codes) or '–'} "
            f"| {r.solved_at or ('never' if r.status == 'ok' else '–')} | {sup_str} |"
        )
    examples = [r for r in good][:2] + [r for r in too_easy][:1]
    if examples:
        lines += ["", "## 8. Example clue sets", ""]
        for r in examples:
            lines.append(f"**{r.title} ({r.year})**: guesser solved at clue {r.solved_at} · guesses: {', '.join(r.guesses)}")
            lines.append("")
            lines += [f"{i}. {c}" for i, c in enumerate(r.clues, start=1)]
            lines.append("")
    path.write_text("\n".join(lines) + "\n")


async def run(args) -> None:
    s = get_settings()
    rng = random.Random(args.seed)
    tmdb, wiki = TmdbClient(s, rng=rng), WikipediaClient(s)
    provider = GroqProvider(s.groq_api_key.get_secret_value() if s.groq_api_key else "", rpm=s.groq_rpm, tpm=s.groq_tpm, max_wait_seconds=90)
    started, t0 = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), time.monotonic()
    results: list[MovieResult] = []
    exclude: set[int] = set()
    stopped = None
    for i, (lang, dec) in enumerate(plan(args.n, rng), start=1):
        r = None
        try:
            for tries in range(3):  # a flaky TMDB connection shouldn't cost a sample (B10)
                try:
                    r = await evaluate_movie(provider, tmdb, wiki, s, lang, dec, exclude, rng)
                    break
                except UpstreamError as e:
                    print(f"[{i}] upstream error (try {tries + 1}/3): {e}")
                    await asyncio.sleep(3)
        except QuotaExhausted as e:
            stopped = f"free quota exhausted after {len(results)} movies (retry in {e.retry_after/60:.0f} min)"
            print(stopped)
            break
        if r is None:
            continue
        results.append(r)
        print(f"[{i}/{args.n}] {r.title} ({r.year}) {lang} {r.status} attempts={r.attempts} first_fail={r.first_failure_codes} solved_at={r.solved_at} support={dict(Counter(r.support))}", flush=True)
    meta = {"started": started, "minutes": (time.monotonic() - t0) / 60, "seed": args.seed, "clue_model": s.clue_model,
            "fallbacks": s.clue_model_fallbacks, "stopped": stopped}
    raw_dir = BACKEND_DIR / "eval_runs"
    raw_dir.mkdir(exist_ok=True)
    (raw_dir / f"{datetime.now():%Y%m%d-%H%M%S}.json").write_text(json.dumps({"meta": meta, "results": [asdict(r) for r in results]}, indent=1, ensure_ascii=False))
    out = Path(args.out)
    write_report(results, out, meta)
    print(f"wrote {out}")


def main() -> None:
    p = argparse.ArgumentParser(description="Offline eval of Spoiler Alert clue generation")
    p.add_argument("--n", type=int, default=30)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", default=str(BACKEND_DIR.parent / "docs" / "EVAL_REPORT.md"))
    p.add_argument("--log-level", default="WARNING")
    args = p.parse_args()
    setup_logging(args.log_level)
    asyncio.run(run(args))
