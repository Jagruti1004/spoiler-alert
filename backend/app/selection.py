"""Build one playable round: pick a movie for the filters, fetch its plot, generate clues.

Anything that makes a movie unusable (no Wikipedia article, plot too short, clues failing
validation twice, an upstream hiccup for that one movie) is logged with a reason and we try
another movie, up to `max_movie_attempts`. Only QuotaExhausted stops immediately: trying more
movies can't help when the clue writer has no quota left.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field

from pydantic import BaseModel, field_validator

from .clues import CluesRejected, GeneratedClues, generate_clues
from .config import DECADES, LANGUAGES, Settings
from .http import UpstreamError
from .llm.providers import Provider
from .tmdb import MovieMeta, TmdbClient
from .wikipedia import WikiPlot, WikipediaClient

log = logging.getLogger(__name__)


class Filters(BaseModel):
    decades: list[str]
    language: str  # "hi" | "en" | "both"

    @field_validator("decades")
    @classmethod
    def _decades(cls, v: list[str]) -> list[str]:
        v = sorted(set(v))
        if not v or any(d not in DECADES for d in v):
            raise ValueError(f"decades must be a non-empty subset of {sorted(DECADES)}")
        return v

    @field_validator("language")
    @classmethod
    def _language(cls, v: str) -> str:
        if v not in LANGUAGES | {"both"}:
            raise ValueError("language must be 'hi', 'en' or 'both'")
        return v

    def languages(self) -> list[str]:
        return sorted(LANGUAGES) if self.language == "both" else [self.language]


@dataclass
class PreparedRound:
    meta: MovieMeta
    plot: WikiPlot
    generated: GeneratedClues
    skipped: list[dict] = field(default_factory=list)  # movies rejected on the way, with reasons


class NoRoundAvailable(RuntimeError):
    def __init__(self, skipped: list[dict]):
        super().__init__(f"no playable movie after {len(skipped)} attempts")
        self.skipped = skipped


async def prepare_round(
    filters: Filters,
    exclude: set[int],
    tmdb: TmdbClient,
    wiki: WikipediaClient,
    provider: Provider,
    settings: Settings,
    rng: random.Random | None = None,
) -> PreparedRound:
    rng = rng or random.Random()
    exclude = set(exclude)
    skipped: list[dict] = []

    for _ in range(settings.max_movie_attempts):
        # "Both" languages / several decades: pick one combination per round at random, so
        # rounds mix evenly instead of being dominated by the larger English pool.
        language = rng.choice(filters.languages())
        decade = rng.choice(filters.decades)
        try:
            candidate = await tmdb.random_candidate(language, decade, exclude)
            if candidate is None:
                skipped.append({"reason": "pool_exhausted", "language": language, "decade": decade})
                continue
            exclude.add(candidate["id"])
            meta = await tmdb.details(candidate["id"])
            plot = await wiki.plot(meta.title, meta.year, meta.wikidata_id)
        except UpstreamError as e:
            skipped.append({"reason": "upstream", "service": e.service, "detail": str(e)})
            continue

        def skip(reason: str, **extra) -> None:
            entry = {"reason": reason, "tmdb_id": meta.tmdb_id, "title": meta.title, **extra}
            skipped.append(entry)
            log.info("movie_skipped", extra=entry)

        if plot is None:
            skip("no_plot")
            continue
        if plot.words < settings.min_plot_words:
            skip("plot_too_short", words=plot.words)
            continue
        try:
            generated = await generate_clues(provider, settings, meta, plot.text)
        except CluesRejected as e:
            skip("clues_rejected", codes=sorted({v.code for v in e.failures[-1]}))
            continue
        return PreparedRound(meta=meta, plot=plot, generated=generated, skipped=skipped)

    raise NoRoundAvailable(skipped)
