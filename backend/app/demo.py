"""Generate one real round in the terminal (uses your TMDB + Groq keys).

    uv run spoiler-demo --decades 2000s 2010s --language both
    uv run spoiler-demo --tmdb-id 20453          # a specific movie (3 Idiots)
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from .clues import CluesRejected, generate_clues
from .config import DECADES, get_settings
from .http import UpstreamError
from .llm.providers import GroqProvider, QuotaExhausted
from .logging_setup import setup_logging
from .selection import Filters, NoRoundAvailable, prepare_round
from .tmdb import TmdbClient
from .wikipedia import WikipediaClient


async def run(args: argparse.Namespace) -> int:
    s = get_settings()
    tmdb, wiki = TmdbClient(s), WikipediaClient(s)
    provider = GroqProvider(s.groq_api_key.get_secret_value() if s.groq_api_key else "", rpm=s.groq_rpm, tpm=s.groq_tpm)
    try:
        if args.tmdb_id:
            meta = await tmdb.details(args.tmdb_id)
            plot = await wiki.plot(meta.title, meta.year, meta.wikidata_id)
            if plot is None:
                print("No Wikipedia plot found for this movie.")
                return 1
            generated = await generate_clues(provider, s, meta, plot.text)
            skipped = []
        else:
            r = await prepare_round(Filters(decades=args.decades, language=args.language), set(), tmdb, wiki, provider, s)
            meta, plot, generated, skipped = r.meta, r.plot, r.generated, r.skipped
    except QuotaExhausted as e:
        print(f"The clue writer is resting. Try again in ~{e.retry_after / 60:.0f} min.")
        return 2
    except (NoRoundAvailable, CluesRejected, UpstreamError) as e:
        print(f"Could not build a round: {e}")
        return 1

    for s_ in skipped:
        print(f"  (skipped {s_.get('title', '?')}: {s_['reason']})")
    print(f"\n🎬 {meta.title} ({meta.year}) · tmdb {meta.tmdb_id} · plot {plot.words} words · {plot.url}")
    print(f"   model {generated.model} · attempt {generated.attempts} · {generated.seconds}s")
    if generated.failures:
        print("   first-attempt failures: " + "; ".join(str(v) for v in generated.failures[:6]))
    print()
    for i, c in enumerate(generated.clues.clues, start=1):
        print(f"{i:>2}. {c.text}")
        if args.evidence:
            print(f"    ↳ \"{c.evidence}\"")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="Generate one Spoiler Alert round")
    p.add_argument("--decades", nargs="+", default=["2000s", "2010s"], choices=sorted(DECADES))
    p.add_argument("--language", default="both", choices=["hi", "en", "both"])
    p.add_argument("--tmdb-id", type=int)
    p.add_argument("--evidence", action="store_true", help="also print evidence quotes")
    p.add_argument("--log-level", default="WARNING")
    args = p.parse_args()
    setup_logging(args.log_level)
    sys.exit(asyncio.run(run(args)))
