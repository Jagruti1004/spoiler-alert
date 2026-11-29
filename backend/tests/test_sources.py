"""TMDB + Wikipedia clients against mocked HTTP (httpx.MockTransport)."""

import random

import httpx
import pytest

from app.http import UpstreamError, get_json
from app.tmdb import TmdbClient
from app.wikipedia import WikipediaClient, extract_plot_section, trim_words

from .conftest import PLOT, mock_client

ARTICLE = f"""The Keeper of Storms is a 2011 film.

== Plot ==
{PLOT}

=== Aftermath ===
Biscuit gets a statue.

== Cast ==
Arjun Kapoorwala as Ravi
"""


async def _no_sleep(*_):
    return None


# ------------------------------------------------------------------ http helper


async def test_get_json_retries_5xx_and_non_json_then_succeeds(monkeypatch):
    monkeypatch.setattr("app.http.asyncio.sleep", _no_sleep)
    replies = iter([httpx.Response(503), httpx.Response(200, text=""), httpx.Response(200, json={"ok": 1})])
    client = mock_client(lambda req: next(replies))
    assert await get_json(client, "tmdb", "https://x.test/a") == {"ok": 1}


async def test_get_json_does_not_retry_4xx_and_hides_url(monkeypatch):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(401)

    with pytest.raises(UpstreamError) as e:
        await get_json(mock_client(handler), "tmdb", "https://x.test/a", {"api_key": "SECRET"})
    assert len(calls) == 1
    assert "SECRET" not in str(e.value)


# ------------------------------------------------------------------ TMDB


def discover_page(ids):
    return {"total_pages": 3, "results": [{"id": i, "title": f"M{i}"} for i in ids]}


async def test_discover_uses_language_specific_vote_threshold(settings):
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json=discover_page([1, 2]))

    tmdb = TmdbClient(settings, mock_client(handler), random.Random(1))
    await tmdb.random_candidate("hi", "1990s", set())
    first = seen[0]
    assert first["with_original_language"] == "hi"
    assert first["vote_count.gte"] == str(settings.min_votes_hi)
    assert first["primary_release_date.gte"] == "1990-01-01"
    assert first["primary_release_date.lte"] == "1999-12-31"
    assert first["sort_by"] == "popularity.desc"
    assert first["api_key"] == "test-tmdb-key"

    seen.clear()
    tmdb.cache = type(tmdb.cache)(60)
    await tmdb.random_candidate("en", "2020s", set())
    assert seen[0]["vote_count.gte"] == str(settings.min_votes_en)


async def test_random_candidate_skips_excluded_movies(settings):
    pages = {"1": [1, 2], "2": [3, 4], "3": [5]}
    handler = lambda req: httpx.Response(200, json=discover_page(pages[req.url.params["page"]]))
    tmdb = TmdbClient(settings, mock_client(handler), random.Random(0))
    for _ in range(10):
        got = await tmdb.random_candidate("en", "2010s", exclude={1, 2, 3, 4})
        assert got["id"] == 5
    assert await tmdb.random_candidate("en", "2010s", exclude={1, 2, 3, 4, 5}) is None


async def test_details_parses_cast_and_external_ids(settings):
    body = {
        "id": 4242, "title": "The Keeper of Storms", "original_title": "Toofan", "release_date": "2011-05-01",
        "original_language": "hi", "poster_path": "/p.jpg",
        "credits": {"cast": [{"name": "Arjun Kapoorwala", "character": "Ravi Mehra"}]},
        "external_ids": {"wikidata_id": "Q123", "imdb_id": "tt1"},
    }

    def handler(req):
        assert req.url.params["append_to_response"] == "credits,external_ids"  # one request, not three
        return httpx.Response(200, json=body)

    meta = await TmdbClient(settings, mock_client(handler)).details(4242)
    assert (meta.year, meta.wikidata_id, meta.cast[0].character) == (2011, "Q123", "Ravi Mehra")
    assert meta.poster == "https://image.tmdb.org/t/p/w500/p.jpg"


async def test_search_maps_results_and_caches(settings):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={"results": [{"id": 7, "title": "Seven", "release_date": "1995-09-22", "poster_path": None}]})

    tmdb = TmdbClient(settings, mock_client(handler))
    assert await tmdb.search("Seven") == {"results": [{"tmdb_id": 7, "title": "Seven", "year": 1995, "poster": None}], "page": 1, "has_more": False}
    await tmdb.search("seven ")  # same query after trimming/lowercasing -> cache hit
    assert len(calls) == 1
    assert (await tmdb.search("s"))["results"] == []  # too short, no request


def _hit(id, title, year, lang="en", votes=0, original=None):
    return {"id": id, "title": title, "original_title": original or title, "release_date": f"{year}-01-01",
            "original_language": lang, "vote_count": votes, "poster_path": None}


async def test_search_ranks_exact_title_and_playable_movies_first(settings):
    # TMDB's own order for "pink": Pink (2016, Hindi) is 9th and used to be cut off at 8.
    tmdb_order = [_hit(i, f"Pink Thing {i}", 1980, votes=2000 - i) for i in range(8)] + [
        _hit(100, "Pink", 2021, votes=6), _hit(101, "Pink", 2016, "hi", votes=262), _hit(102, "Pink", 2016, "es", votes=11),
        _hit(103, "Pretty in Pink", 1986, votes=1276),
    ]
    tmdb = TmdbClient(settings, mock_client(lambda r: httpx.Response(200, json={"results": tmdb_order})))
    ids = [m["tmdb_id"] for m in (await tmdb.search("Pink"))["results"]]
    assert ids[:3] == [101, 100, 102]  # exact titles first; the playable one (hi, 1990+) on top
    assert ids[3] == 0  # then titles starting with the query, most-voted first


async def test_search_with_trailing_year_also_searches_that_year(settings):
    seen = []

    def handler(req):
        p = dict(req.url.params)
        seen.append(p)
        if p.get("year") == "1984":
            return httpx.Response(200, json={"results": [_hit(1, "Wonder Woman", 1984, votes=1)]})
        return httpx.Response(200, json={"results": [_hit(2, "Wonder Woman", 2017, votes=20000), _hit(3, "Wonder Woman 1984", 2020, votes=9000)]})

    ids = [m["tmdb_id"] for m in (await TmdbClient(settings, mock_client(handler)).search("wonder woman 1984"))["results"]]
    assert ids[0] == 3  # a title that really ends in a year still wins
    assert set(ids) == {1, 2, 3}
    assert {s.get("query") for s in seen} == {"wonder woman 1984", "wonder woman"}


async def test_search_later_pages_keep_tmdb_order_and_report_has_more(settings):
    def handler(req):
        p = dict(req.url.params)
        assert p["page"] == "2" and "year" not in p
        return httpx.Response(200, json={"total_pages": 63, "results": [_hit(9, "Zebra", 1999), _hit(8, "Pink", 2016, "hi", 262)]})

    out = await TmdbClient(settings, mock_client(handler)).search("pink", page=2)
    assert [m["tmdb_id"] for m in out["results"]] == [9, 8]  # not re-ranked
    assert out["has_more"] is True  # capped at MAX_SEARCH_PAGES, well below 63


# ------------------------------------------------------------------ Wikipedia


def test_extract_plot_section_drops_subheadings_and_stops_at_next_section():
    section = extract_plot_section(ARTICLE)
    assert section.startswith("Ravi Mehra is a lighthouse keeper")
    assert "Biscuit gets a statue." in section and "Aftermath" not in section
    assert "Arjun Kapoorwala as Ravi" not in section


def test_extract_plot_section_missing():
    assert extract_plot_section("Intro only.\n\n== Cast ==\nSomeone") is None


def test_trim_words_keeps_whole_sentences():
    out = trim_words(PLOT, 30)
    assert out.endswith(".") and len(out.split()) <= 30


def wiki_handler(search_hits=None, enwiki="The Keeper of Storms"):
    def handler(req):
        p = req.url.params
        if "wikidata" in req.url.host:
            sitelinks = {"enwiki": {"title": enwiki}} if enwiki else {}
            return httpx.Response(200, json={"entities": {p["ids"]: {"sitelinks": sitelinks}}})
        if p.get("list") == "search":
            return httpx.Response(200, json={"query": {"search": [{"title": t} for t in (search_hits or [])]}})
        return httpx.Response(200, json={"query": {"pages": [{"title": p["titles"], "extract": ARTICLE}]}})
    return handler


async def test_plot_via_wikidata(settings):
    wiki = WikipediaClient(settings, mock_client(wiki_handler()))
    plot = await wiki.plot("The Keeper of Storms", 2011, "Q123")
    assert plot.url == "https://en.wikipedia.org/wiki/The_Keeper_of_Storms"
    assert plot.words > 150


async def test_plot_falls_back_to_search_and_rejects_wrong_titles(settings):
    wiki = WikipediaClient(settings, mock_client(wiki_handler(search_hits=["Storms (novel)", "The Keeper of Storms (2011 film)"], enwiki=None)))
    plot = await wiki.plot("The Keeper of Storms", 2011, None)
    assert plot.article_title == "The Keeper of Storms (2011 film)"

    wiki = WikipediaClient(settings, mock_client(wiki_handler(search_hits=["Storms (novel)"], enwiki=None)))
    assert await wiki.plot("The Keeper of Storms", 2011, "Q123") is None
