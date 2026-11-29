import random

import httpx
import pytest
from pydantic import ValidationError

from app.llm.providers import GroqProvider, QuotaExhausted, ScriptedProvider, Throttle, parse_reset, retry_delay
from app.selection import Filters, NoRoundAvailable, prepare_round
from app.wikipedia import WikiPlot

from .conftest import PLOT, clue_json, make_meta, mock_client

# ------------------------------------------------------------------ filters


def test_filters_validation():
    f = Filters(decades=["2010s", "1990s", "2010s"], language="both")
    assert f.decades == ["1990s", "2010s"] and f.languages() == ["en", "hi"]
    with pytest.raises(ValidationError):
        Filters(decades=["1980s"], language="en")
    with pytest.raises(ValidationError):
        Filters(decades=[], language="en")
    with pytest.raises(ValidationError):
        Filters(decades=["2000s"], language="fr")


# ------------------------------------------------------------------ prepare_round


class FakeTmdb:
    def __init__(self, ids):
        self.ids = list(ids)
        self.excludes = []

    async def random_candidate(self, language, decade, exclude):
        self.excludes.append(set(exclude))
        fresh = [i for i in self.ids if i not in exclude]
        return {"id": fresh[0]} if fresh else None

    async def details(self, tmdb_id):
        return make_meta(tmdb_id=tmdb_id)


class FakeWiki:
    def __init__(self, plots):
        self.plots = plots  # tmdb_id -> text or None

    async def plot(self, title, year, wikidata_id):  # keyed by call order instead
        text = self.plots.pop(0)
        return None if text is None else WikiPlot("T", "https://en.wikipedia.org/wiki/T", text)


async def test_skips_unusable_movies_then_succeeds(settings):
    tmdb = FakeTmdb([1, 2, 3])
    wiki = FakeWiki([None, "too short plot", PLOT])
    r = await prepare_round(Filters(decades=["2010s"], language="hi"), {99}, tmdb, wiki, ScriptedProvider([clue_json()]), settings, random.Random(0))
    assert r.meta.tmdb_id == 3
    assert [s["reason"] for s in r.skipped] == ["no_plot", "plot_too_short"]
    assert 99 in tmdb.excludes[0]  # session history is respected
    assert {1, 2} <= tmdb.excludes[-1]  # rejected movies are not retried


async def test_rejected_clues_move_on_to_another_movie(settings):
    bad = '{"clues": []}'
    r = await prepare_round(
        Filters(decades=["2010s"], language="en"), set(), FakeTmdb([1, 2]), FakeWiki([PLOT, PLOT]),
        ScriptedProvider([bad, bad, clue_json()]), settings,
    )
    assert r.meta.tmdb_id == 2 and r.skipped[0]["reason"] == "clues_rejected"


async def test_gives_up_after_max_attempts(settings):
    with pytest.raises(NoRoundAvailable):
        await prepare_round(Filters(decades=["2010s"], language="en"), set(), FakeTmdb(range(10)), FakeWiki([None] * 10), ScriptedProvider([]), settings)


async def test_quota_exhaustion_stops_immediately(settings):
    p = ScriptedProvider([QuotaExhausted("a", 60), QuotaExhausted("b", 60)])
    with pytest.raises(QuotaExhausted):
        await prepare_round(Filters(decades=["2010s"], language="en"), set(), FakeTmdb([1, 2]), FakeWiki([PLOT, PLOT]), p, settings)


# ------------------------------------------------------------------ provider


def test_parse_reset():
    assert parse_reset("7.66s") == pytest.approx(7.66)
    assert parse_reset("2m59.5s") == pytest.approx(179.5)
    assert parse_reset("1h2m3s") == 3723
    assert parse_reset("120ms") == pytest.approx(0.12)
    assert parse_reset(None) is None


def test_retry_delay_prefers_retry_after_and_ignores_daily_request_reset():
    assert retry_delay(httpx.Headers({"retry-after": "12"}), 0) == 12
    h = httpx.Headers({"x-ratelimit-reset-requests": "3h", "x-ratelimit-reset-tokens": "4s"})
    assert retry_delay(h, 0) == 4


async def test_throttle_waits_when_token_budget_is_full():
    now = [0.0]
    slept = []

    async def sleep(s):
        slept.append(s)
        now[0] += s

    t = Throttle(rpm=10, tpm=1000, clock=lambda: now[0], sleep=sleep)
    await t.acquire(800)
    await t.acquire(800)  # doesn't fit -> waits for the window
    assert slept and slept[0] == pytest.approx(60.0)


async def _no_sleep(*_):
    return None


async def test_groq_long_429_raises_quota_exhausted_and_short_429_retries():
    replies = iter([
        httpx.Response(429, headers={"retry-after": "3"}),
        httpx.Response(200, json={"choices": [{"message": {"content": "<think>hmm</think>{\"ok\": 1}"}}], "usage": {"total_tokens": 10}}),
        httpx.Response(429, headers={"retry-after": "3600"}),
    ])
    p = GroqProvider("k", client=mock_client(lambda r: next(replies)), sleep=_no_sleep)
    assert await p.complete([{"role": "user", "content": "x"}], "m", 0.5) == '{"ok": 1}'
    with pytest.raises(QuotaExhausted) as e:
        await p.complete([{"role": "user", "content": "x"}], "m", 0.5)
    assert e.value.retry_after == 3600


async def test_groq_schema_rejection_is_returned_as_invalid_reply():
    p = GroqProvider("k", client=mock_client(lambda r: httpx.Response(400, text='{"error":{"code":"json_validate_failed"}}')), sleep=_no_sleep)
    out = await p.complete([{"role": "user", "content": "x"}], "m", 0.5, json_schema={"type": "object"})
    assert out.startswith("<<invalid json")


async def test_groq_sends_strict_json_schema_and_bearer_key():
    seen = {}

    def handler(req):
        import json
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    p = GroqProvider("secret-k", client=mock_client(handler), sleep=_no_sleep)
    await p.complete([{"role": "user", "content": "x"}], "m", 0.5, json_schema={"type": "object"}, extra={"reasoning_effort": "low"})
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True
    assert seen["body"]["reasoning_effort"] == "low"
    assert seen["auth"] == "Bearer secret-k"


async def test_exhausted_model_is_skipped_without_a_request_until_reset():
    now = [0.0]
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(429, headers={"retry-after": "600"})

    p = GroqProvider("k", client=mock_client(handler), sleep=_no_sleep, clock=lambda: now[0])
    with pytest.raises(QuotaExhausted):
        await p.complete([{"role": "user", "content": "x"}], "m", 0.5)
    assert not p.has_capacity("m", 10) and p.blocked_for("m") == 600
    with pytest.raises(QuotaExhausted) as e:
        await p.complete([{"role": "user", "content": "x"}], "m", 0.5)
    assert len(calls) == 1 and e.value.retry_after == 600  # no second request
    now[0] = 601
    assert p.has_capacity("m", 10)
