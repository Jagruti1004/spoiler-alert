"""TMDB client: discover (random well-known movie for the filters), details (+credits,
+external_ids in ONE request via append_to_response), and search (guess autocomplete).

The API key goes in the `api_key` query parameter. httpx logs full request URLs at INFO
level, so app logging sets the `httpx` logger to WARNING (see app/logging_setup.py) and our
own errors never include the URL.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from .cache import TTLCache
from .config import DECADES, Settings
from .http import get_json
from .text import normalize

API = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/"
RESULTS_PER_PAGE = 20
MAX_SEARCH_PAGES = 10  # 200 results is far past where any answer would be


def poster_url(path: str | None, size: str = "w500") -> str | None:
    return f"{IMAGE_BASE}{size}{path}" if path else None


@dataclass
class CastMember:
    name: str
    character: str


@dataclass
class MovieMeta:
    tmdb_id: int
    title: str
    original_title: str
    year: int | None
    language: str
    poster_path: str | None
    cast: list[CastMember] = field(default_factory=list)
    wikidata_id: str | None = None
    imdb_id: str | None = None

    @property
    def poster(self) -> str | None:
        return poster_url(self.poster_path)


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and len(date) >= 4 and date[:4].isdigit() else None


_TRAILING_YEAR = re.compile(r"^(.*?)\s+((?:19|20)\d{2})$")
_ARTICLES = ("the ", "a ", "an ")


def _search_rank(m: dict[str, Any], queries: list[str]) -> tuple:
    """Sort key: exact title (what was typed beats the year-stripped title) > title starts
    with the query > the rest; then movies this game can actually ask about (English/Hindi,
    1990+); then the most-voted. Python's sort is stable, so TMDB's order breaks ties."""
    titles = {normalize(m.get("title") or ""), normalize(m.get("original_title") or "")}
    bare = {t.removeprefix(a) for t in titles for a in _ARTICLES if t.startswith(a)} | titles
    qs = [normalize(q) for q in queries]
    exact = [i for i, q in enumerate(qs) if q in titles]
    if exact:
        match = exact[0]
    elif any(t.startswith(q) for t in bare for q in qs):
        match = len(qs)
    else:
        match = len(qs) + 1
    year = _year(m.get("release_date")) or 0
    playable = m.get("original_language") in ("en", "hi") and year >= 1990
    return (match, not playable, -(m.get("vote_count") or 0))


class TmdbClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None, rng: random.Random | None = None):
        if settings.tmdb_api_key is None:
            raise RuntimeError("TMDB_API_KEY is not set (add it to backend/.env)")
        self._key = settings.tmdb_api_key.get_secret_value()
        self.s = settings
        self.client = client or httpx.AsyncClient(timeout=settings.http_timeout)
        self.cache = TTLCache(settings.cache_ttl_seconds)
        self.rng = rng or random.Random()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = dict(params or {})
        cache_key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        hit = self.cache.get(cache_key)
        if hit is not None:
            return hit
        data = await get_json(self.client, "tmdb", f"{API}{path}", {**params, "api_key": self._key})
        self.cache.set(cache_key, data)
        return data

    def min_votes(self, language: str) -> int:
        return self.s.min_votes_hi if language == "hi" else self.s.min_votes_en

    def discover_params(self, language: str, decade: str, page: int) -> dict[str, Any]:
        start, end = DECADES[decade]
        return {
            "with_original_language": language,
            "primary_release_date.gte": start,
            "primary_release_date.lte": end,
            "vote_count.gte": self.min_votes(language),
            "sort_by": "popularity.desc",
            "include_adult": "false",
            "page": page,
        }

    async def random_candidate(self, language: str, decade: str, exclude: set[int]) -> dict[str, Any] | None:
        """One random movie (raw discover result) from the top N for this language+decade,
        not in `exclude`. Picks a random page, then a random unseen item on it."""
        max_pages = max(1, self.s.top_n // RESULTS_PER_PAGE)
        first = await self._get("/discover/movie", self.discover_params(language, decade, 1))
        total_pages = min(max_pages, int(first.get("total_pages") or 1))
        pages = list(range(1, total_pages + 1))
        self.rng.shuffle(pages)
        for page in pages:
            data = first if page == 1 else await self._get(
                "/discover/movie", self.discover_params(language, decade, page)
            )
            fresh = [m for m in data.get("results", []) if m["id"] not in exclude]
            if fresh:
                return self.rng.choice(fresh)
        return None

    async def details(self, tmdb_id: int) -> MovieMeta:
        d = await self._get(f"/movie/{tmdb_id}", {"append_to_response": "credits,external_ids"})
        cast = [
            CastMember(name=c.get("name") or "", character=c.get("character") or "")
            for c in (d.get("credits") or {}).get("cast", [])[:15]
        ]
        ext = d.get("external_ids") or {}
        return MovieMeta(
            tmdb_id=d["id"],
            title=d.get("title") or "",
            original_title=d.get("original_title") or "",
            year=_year(d.get("release_date")),
            language=d.get("original_language") or "",
            poster_path=d.get("poster_path"),
            cast=cast,
            wikidata_id=ext.get("wikidata_id"),
            imdb_id=ext.get("imdb_id"),
        )

    async def popular_posters(self, language: str, limit: int = 20) -> list[str]:
        """Poster URLs of popular well-known films, for the decorative backdrop only.
        Live + TTL-cached like everything else; never linked to the current answer."""
        data = await self._get("/discover/movie", {
            "with_original_language": language, "sort_by": "popularity.desc",
            "vote_count.gte": self.min_votes(language), "include_adult": "false", "page": 1,
        })
        return [u for m in data.get("results", [])[:limit] if (u := poster_url(m.get("poster_path"), "w342"))]

    async def search(self, query: str, page: int = 1) -> dict[str, Any]:
        """Guess autocomplete, 20 results per page (TMDB's page size), for infinite scroll.

        Page 1 is re-ranked: TMDB's relevance order buries short exact titles (for "pink",
        Pink (2016) is 9th, behind Pink Flamingos and The Pink Panther), DECISIONS_LOG B15.
        Later pages keep TMDB's order; the client drops any duplicates. A trailing year
        ("pink 2016") also searches the bare title filtered to that year (page 1 only)."""
        query = query.strip()
        if len(query) < 2:
            return {"results": [], "page": page, "has_more": False}
        data = await self._get("/search/movie", {"query": query.lower(), "include_adult": "false", "page": page})
        results = list(data.get("results", []))
        has_more = page < min(int(data.get("total_pages") or 1), MAX_SEARCH_PAGES)
        if page == 1:
            queries = [query]
            # The full text is searched too, because some titles end in a year (Wonder Woman 1984).
            if (m := _TRAILING_YEAR.match(query)) and len(m.group(1).strip()) >= 2:
                title, year = m.group(1).strip(), m.group(2)
                more = await self._get("/search/movie", {"query": title.lower(), "year": year, "include_adult": "false"})
                seen = {r["id"] for r in results}
                results = [r for r in more.get("results", []) if r["id"] not in seen] + results
                queries.append(title)
            results.sort(key=lambda r: _search_rank(r, queries))
        return {
            "results": [
                {
                    "tmdb_id": m["id"],
                    "title": m.get("title") or "",
                    "year": _year(m.get("release_date")),
                    "poster": poster_url(m.get("poster_path"), "w92"),
                }
                for m in results
            ],
            "page": page,
            "has_more": has_more,
        }
