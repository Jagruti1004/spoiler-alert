"""API tests against a real Postgres (row locks, JSONB, partial indexes are Postgres features).

Local: createdb spoiler_alert_test   CI: a postgres service container.
Set TEST_DATABASE_URL to override. The tests skip (not fail) if Postgres isn't reachable.
TMDB / Wikipedia / Groq are never called: the round "preparer" and TMDB are fakes.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.clues import GeneratedClues
from app.db import Base, make_sessionmaker
from app.llm.providers import QuotaExhausted
from app.main import create_app
from app.rounds import RoundService
from app.selection import PreparedRound
from app.validator import Clue, ClueSet
from app.wikipedia import WikiPlot

from .conftest import GOOD_CLUES, PLOT, make_meta

DB_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+asyncpg://localhost/spoiler_alert_test")
TOKEN = "player-token-aaaaaaaaaaaa"
OTHER = "player-token-bbbbbbbbbbbb"
FILTERS = {"decades": ["2000s", "2010s"], "language": "both"}


class FakeClock:
    def __init__(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakePreparer:
    """Hands out movies 101, 102, 103... skipping excluded ones. Records every call."""

    def __init__(self):
        self.calls: list[set[int]] = []
        self.quota = False

    async def __call__(self, filters, exclude):
        self.calls.append(set(exclude))
        if self.quota:
            raise QuotaExhausted("out", 600)
        tmdb_id = next(i for i in range(101, 999) if i not in exclude)
        return PreparedRound(
            meta=make_meta(tmdb_id=tmdb_id),
            plot=WikiPlot("The Keeper of Storms", "https://en.wikipedia.org/wiki/The_Keeper_of_Storms", PLOT),
            generated=GeneratedClues(clues=ClueSet(clues=[Clue(text=t, evidence=e) for t, e in GOOD_CLUES]), model="m", attempts=1),
        )


class FakeTmdb:
    async def details(self, tmdb_id):
        return make_meta(tmdb_id=tmdb_id)

    async def popular_posters(self, language):
        return [f"https://image.tmdb.org/t/p/w342/{language}{i}.jpg" for i in range(3)]

    async def search(self, q, page=1):
        hit = {"tmdb_id": 100 + page, "title": "The Keeper of Storms", "year": 2011, "poster": None}
        return {"results": [hit], "page": page, "has_more": page < 2}


@pytest.fixture
async def env(settings):
    engine = create_async_engine(DB_URL)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except (OSError, Exception) as e:  # noqa: BLE001
        await engine.dispose()
        pytest.skip(f"Postgres not reachable at {DB_URL}: {type(e).__name__}")
    clock, preparer = FakeClock(), FakePreparer()
    svc = RoundService(settings, make_sessionmaker(engine), preparer, clock)
    app = create_app(settings, service=svc, tmdb=FakeTmdb())
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    class Env:
        pass

    e = Env()
    e.client, e.clock, e.preparer, e.svc, e.app = client, clock, preparer, svc, app
    yield e
    await svc.drain()
    await client.aclose()
    await engine.dispose()


def h(token=TOKEN):
    return {"x-player-token": token}


async def start(env, token=TOKEN, **body):
    r = await env.client.post("/rounds", json={**FILTERS, **body}, headers=h(token))
    assert r.status_code == 200, r.text
    await env.svc.drain()  # let the prefetch finish so tests are deterministic
    return r.json()


# ------------------------------------------------------------------ basics


async def test_health(env):
    assert (await env.client.get("/health")).json() == {"status": "ok"}


async def test_player_token_required(env):
    r = await env.client.post("/rounds", json=FILTERS)
    assert r.status_code == 401 and r.json()["error"]["code"] == "missing_player_token"


async def test_invalid_filters_get_a_clear_error(env):
    r = await env.client.post("/rounds", json={"decades": ["1970s"], "language": "en"}, headers=h())
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"


async def test_new_round_shows_only_clue_one_and_never_the_answer(env):
    body = await start(env)
    assert body["clue_number"] == 1 and body["clues"] == [GOOD_CLUES[0][0]]
    assert body["score"] == 10 and body["state"] == "active"
    assert "101" not in str(body) and "tmdb_id" not in body
    deadline = datetime.fromisoformat(body["timer"]["deadline"])
    assert deadline - env.clock.now == timedelta(seconds=30)


# ------------------------------------------------------------------ full flow


async def test_skip_wrong_correct_then_result(env):
    rid = (await start(env))["id"]
    r = (await env.client.post(f"/rounds/{rid}/skip", json={"clue_number": 1}, headers=h())).json()
    assert r["round"]["clue_number"] == 2 and r["round"]["score"] == 9.5

    early = await env.client.get(f"/rounds/{rid}/result", headers=h())
    assert early.status_code == 409 and early.json()["error"]["code"] == "round_in_progress"

    r = (await env.client.post(f"/rounds/{rid}/guess", json={"tmdb_id": 555, "clue_number": 2}, headers=h())).json()
    assert r["correct"] is False and r["round"]["clue_number"] == 3 and r["round"]["score"] == 8.5
    assert len(r["round"]["clues"]) == 3

    r = (await env.client.post(f"/rounds/{rid}/guess", json={"tmdb_id": 101, "clue_number": 3}, headers=h())).json()
    assert r["correct"] is True and r["round"]["state"] == "won" and r["round"]["score"] == 8.5

    res = (await env.client.get(f"/rounds/{rid}/result", headers=h())).json()
    assert res["answer"]["tmdb_id"] == 101 and res["answer"]["title"] == "The Keeper of Storms"
    assert len(res["clues"]) == 10 and res["clues"][0]["evidence_excerpt"]
    assert res["share_line"] == "🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts"
    assert res["source"]["license"] == "CC BY-SA 4.0"


async def test_double_click_is_rejected_as_stale(env):
    rid = (await start(env))["id"]
    await env.client.post(f"/rounds/{rid}/skip", json={"clue_number": 1}, headers=h())
    r = await env.client.post(f"/rounds/{rid}/skip", json={"clue_number": 1}, headers=h())
    assert r.status_code == 409 and r.json()["error"] == {
        "code": "stale_clue", "message": "That clue is no longer current.", "current_clue": 2}


async def test_another_player_cannot_see_my_round(env):
    rid = (await start(env))["id"]
    assert (await env.client.get(f"/rounds/{rid}", headers=h(OTHER))).status_code == 404
    assert (await env.client.get(f"/rounds/{uuid.uuid4()}", headers=h())).status_code == 404


# ------------------------------------------------------------------ server-side timer


async def test_timeout_auto_skips(env):
    rid = (await start(env))["id"]
    env.clock.advance(33)
    r = (await env.client.get(f"/rounds/{rid}", headers=h())).json()
    assert r["clue_number"] == 2 and r["events"] == ["timeout"] and r["score"] == 9.5


async def test_late_guess_is_rejected(env):
    rid = (await start(env))["id"]
    env.clock.advance(33)  # 30 s + 2 s grace has passed
    r = await env.client.post(f"/rounds/{rid}/guess", json={"tmdb_id": 101, "clue_number": 1}, headers=h())
    assert r.status_code == 409 and r.json()["error"]["code"] == "time_up"
    # the timeout was still recorded (committed even though the guess was refused)
    state = (await env.client.get(f"/rounds/{rid}", headers=h())).json()
    assert state["clue_number"] == 2 and state["events"] == ["timeout"]


async def test_guess_inside_grace_window_counts(env):
    rid = (await start(env))["id"]
    env.clock.advance(31)
    r = (await env.client.post(f"/rounds/{rid}/guess", json={"tmdb_id": 101, "clue_number": 1}, headers=h())).json()
    assert r["correct"] is True and r["round"]["score"] == 10


async def test_timeout_on_clue_ten_reveals_answer(env):
    rid = (await start(env))["id"]
    for n in range(1, 10):
        await env.client.post(f"/rounds/{rid}/skip", json={"clue_number": n}, headers=h())
    env.clock.advance(40)
    r = (await env.client.get(f"/rounds/{rid}", headers=h())).json()
    assert r["state"] == "lost" and r["score"] == 0 and r["events"][-1] == "timeout"
    res = (await env.client.get(f"/rounds/{rid}/result", headers=h())).json()
    assert res["answer"]["tmdb_id"] == 101 and "stumped" in res["share_line"]


# ------------------------------------------------------------------ prefetch & no-repeat


async def test_next_round_comes_from_prefetch_and_never_repeats(env):
    first = await start(env)
    assert len(env.preparer.calls) == 2  # live round + prefetch of the next one
    second = await start(env)
    assert len(env.preparer.calls) == 3  # served from the prefetch; only a new prefetch ran
    assert second["id"] != first["id"]
    # the prefetch for round 3 already excluded rounds 1 and 2
    assert {101, 102} <= env.preparer.calls[-1]


async def test_session_storage_excludes_discard_a_stale_prefetch(env):
    await start(env)  # live 101, prefetched 102
    # the browser says it has seen 102 (e.g. from another tab): the prepared round is dropped
    await start(env, exclude_tmdb_ids=[102])
    live_call = env.preparer.calls[2]
    assert {101, 102} <= live_call


async def test_server_history_excludes_previous_movies(env):
    await start(env)
    env.svc.settings.prefetch_enabled = False
    try:
        await env.client.post("/rounds", json={"decades": ["1990s"], "language": "hi"}, headers=h())
        assert 101 in env.preparer.calls[-1]
    finally:
        env.svc.settings.prefetch_enabled = True


# ------------------------------------------------------------------ quota


async def test_quota_exhausted_shows_resting_message_and_stops_calling_groq(env):
    env.svc.settings.prefetch_enabled = False
    try:
        env.preparer.quota = True
        r = await env.client.post("/rounds", json=FILTERS, headers=h())
        assert r.status_code == 503 and r.json()["error"]["code"] == "clue_writer_resting"
        assert r.headers["retry-after"] == "600"
        calls = len(env.preparer.calls)
        r = await env.client.post("/rounds", json=FILTERS, headers=h())
        assert r.status_code == 503 and len(env.preparer.calls) == calls  # not called again while resting
    finally:
        env.svc.settings.prefetch_enabled = True


async def test_prepared_round_is_still_served_while_resting(env):
    await start(env)  # leaves a prepared round
    env.svc.resting_until = env.clock.now + timedelta(minutes=10)
    env.svc.settings.prefetch_enabled = False
    try:
        r = await env.client.post("/rounds", json=FILTERS, headers=h())
        assert r.status_code == 200
    finally:
        env.svc.settings.prefetch_enabled = True


# ------------------------------------------------------------------ rate limit, search, stats


async def test_rate_limit_per_player(env):
    env.app.state.settings.rl_create_round = (2, 60)
    codes = [(await env.client.post("/rounds", json=FILTERS, headers=h())).status_code for _ in range(3)]
    await env.svc.drain()
    assert codes == [200, 200, 429]


async def test_search_is_proxied(env):
    r = await env.client.get("/search", params={"q": "keeper"}, headers=h())
    assert r.json() == {"results": [{"tmdb_id": 101, "title": "The Keeper of Storms", "year": 2011, "poster": None}], "page": 1, "has_more": True}
    r = await env.client.get("/search", params={"q": "keeper", "page": 2}, headers=h())
    assert r.json()["page"] == 2 and r.json()["has_more"] is False
    assert (await env.client.get("/search", params={"q": "keeper", "page": 11}, headers=h())).status_code == 422


async def test_stats(env):
    rid = (await start(env))["id"]
    await env.client.post(f"/rounds/{rid}/skip", json={"clue_number": 1}, headers=h())
    await env.client.post(f"/rounds/{rid}/guess", json={"tmdb_id": 101, "clue_number": 2}, headers=h())
    s = (await env.client.get("/stats")).json()
    assert s == {"rounds_played": 1, "solve_rate": 1.0, "avg_clue_when_solved": 2.0, "avg_score_when_solved": 9.5}


async def test_posters_mix_languages(env):
    r = (await env.client.get("/posters", params={"language": "both"})).json()
    assert r["posters"][:2] == ["https://image.tmdb.org/t/p/w342/en0.jpg", "https://image.tmdb.org/t/p/w342/hi0.jpg"]


async def test_prefetch_waits_for_capacity(env):
    free = {"ok": False}
    env.svc.capacity = lambda: free["ok"]
    env.svc.prefetch_poll_seconds = 0.01
    r = await env.client.post("/rounds", json=FILTERS, headers=h())
    assert r.status_code == 200
    import asyncio
    await asyncio.sleep(0.1)
    assert len(env.preparer.calls) == 1  # live round only; the prefetch is waiting
    free["ok"] = True
    await env.svc.drain()
    assert len(env.preparer.calls) == 2
