"""Fetch a film's English Wikipedia *Plot* section, live.

Route 1 (precise): TMDB external_ids -> Wikidata id -> enwiki sitelink title.
Route 2 (fallback): MediaWiki search for "<title> <year> film", accepted only if the hit's
title starts with the movie title (avoids grabbing the wrong film or a novel).

Then one TextExtracts request returns the whole article as plain text with "== Heading =="
markers, and `extract_plot_section` cuts out the Plot section.

Wikipedia text is CC BY-SA 4.0: we keep it only in memory for the clue call, never store it,
never show it verbatim beyond short evidence excerpts, and always link the article.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from .cache import TTLCache
from .config import Settings
from .http import get_json
from .text import normalize, word_count

WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

PLOT_HEADINGS = ("plot", "plot summary", "synopsis", "storyline", "summary")
_HEADING = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$", flags=re.MULTILINE)


@dataclass
class WikiPlot:
    article_title: str
    url: str
    text: str

    @property
    def words(self) -> int:
        return word_count(self.text)


def article_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))


def extract_plot_section(article: str) -> str | None:
    """Return the text under the first level-2 heading named like 'Plot', up to the next
    level-2 heading. Sub-headings (=== Past ===) are dropped, their text kept."""
    matches = list(_HEADING.finditer(article))
    for i, m in enumerate(matches):
        if len(m.group(1)) == 2 and m.group(2).strip().lower() in PLOT_HEADINGS:
            end = len(article)
            for later in matches[i + 1 :]:
                if len(later.group(1)) == 2:
                    end = later.start()
                    break
            body = _HEADING.sub("", article[m.end() : end])
            paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
            return "\n".join(paragraphs) or None
    return None


def trim_words(text: str, max_words: int) -> str:
    """Keep whole sentences up to ~max_words, so evidence quotes stay quotable."""
    if word_count(text) <= max_words:
        return text
    out, count = [], 0
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        n = word_count(sentence)
        if count + n > max_words and out:
            break
        out.append(sentence)
        count += n
    return " ".join(out)


class WikipediaClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.s = settings
        self.client = client or httpx.AsyncClient(
            timeout=settings.http_timeout, headers={"User-Agent": settings.user_agent}
        )
        self.cache = TTLCache(settings.cache_ttl_seconds, max_items=200)

    async def enwiki_title(self, wikidata_id: str) -> str | None:
        data = await get_json(
            self.client, "wikidata", WIKIDATA_API,
            {"action": "wbgetentities", "ids": wikidata_id, "props": "sitelinks",
             "sitefilter": "enwiki", "format": "json"},
        )
        entity = (data.get("entities") or {}).get(wikidata_id) or {}
        return ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("title")

    async def search_title(self, title: str, year: int | None) -> str | None:
        query = f"{title} {year} film" if year else f"{title} film"
        data = await get_json(
            self.client, "wikipedia", WIKI_API,
            {"action": "query", "list": "search", "srsearch": query, "srlimit": 5,
             "format": "json", "formatversion": 2},
        )
        want = normalize(title)
        for hit in (data.get("query") or {}).get("search", []):
            if normalize(hit["title"]).startswith(want):
                return hit["title"]
        return None

    async def article_text(self, title: str) -> tuple[str, str] | None:
        """(canonical title after redirects, plain-text article) or None."""
        cached = self.cache.get(title)
        if cached is not None:
            return cached
        data = await get_json(
            self.client, "wikipedia", WIKI_API,
            {"action": "query", "prop": "extracts", "explaintext": 1, "titles": title,
             "redirects": 1, "format": "json", "formatversion": 2},
        )
        pages = (data.get("query") or {}).get("pages") or []
        if not pages or pages[0].get("missing") or not pages[0].get("extract"):
            return None
        result = (pages[0]["title"], pages[0]["extract"])
        self.cache.set(title, result)
        return result

    async def plot(self, title: str, year: int | None, wikidata_id: str | None) -> WikiPlot | None:
        article_title = await self.enwiki_title(wikidata_id) if wikidata_id else None
        if not article_title:
            article_title = await self.search_title(title, year)
        if not article_title:
            return None
        got = await self.article_text(article_title)
        if not got:
            return None
        canonical, text = got
        section = extract_plot_section(text)
        if not section:
            return None
        return WikiPlot(
            article_title=canonical,
            url=article_url(canonical),
            text=trim_words(section, self.s.max_plot_words),
        )
