"""HTTP routes. Thin: validate input, rate-limit, call RoundService, shape the response.

The answer (tmdb_id/title) is never in a response for an unfinished round. Only
/rounds/{id}/result reveals it, and only once the round is won or lost.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from . import scoring
from .db import Round
from .errors import ApiError
from .rounds import RoundService
from .selection import Filters
from .tmdb import TmdbClient
from .wikipedia import article_url

router = APIRouter()

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
EVIDENCE_EXCERPT_WORDS = 25


# ------------------------------------------------------------------ dependencies


def service(request: Request) -> RoundService:
    return request.app.state.service


def tmdb_client(request: Request) -> TmdbClient:
    return request.app.state.tmdb


def player_token(x_player_token: Annotated[str | None, Header()] = None) -> str:
    if not x_player_token or not TOKEN_RE.match(x_player_token):
        raise ApiError(401, "missing_player_token", "Send a random device token in the X-Player-Token header.")
    return x_player_token


def client_ip(request: Request) -> str:
    if request.app.state.settings.trust_forwarded_for:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limited(bucket: str):
    """Dependency: one token from the player's bucket and one from the IP's (bigger) bucket."""

    def dep(request: Request, token: Annotated[str | None, Header(alias="x-player-token")] = None) -> None:
        s = request.app.state.settings
        capacity, period = getattr(s, f"rl_{bucket}")
        limiter = request.app.state.limiter
        waits = [limiter.hit(bucket + ":ip", client_ip(request), capacity * s.rl_ip_multiplier, period)]
        if token:
            waits.append(limiter.hit(bucket + ":player", token, capacity, period))
        wait = max(waits)
        if wait > 0:
            raise ApiError(429, "rate_limited", "Slow down a little!", headers={"Retry-After": str(int(wait) + 1)},
                           retry_after_seconds=int(wait) + 1)

    return Depends(dep)


Service = Annotated[RoundService, Depends(service)]
Token = Annotated[str, Depends(player_token)]


# ------------------------------------------------------------------ schemas


class CreateRound(Filters):
    # Movies this browser has already seen this session (kept in sessionStorage). Merged
    # with the server's own history of this player's rounds.
    exclude_tmdb_ids: list[int] = Field(default_factory=list)


class GuessBody(BaseModel):
    tmdb_id: int
    clue_number: int = Field(ge=1, le=10)  # which clue the player was looking at


class SkipBody(BaseModel):
    clue_number: int = Field(ge=1, le=10)


class TimerView(BaseModel):
    deadline: datetime | None  # client counts down to this (display only)
    server_now: datetime  # so the client can correct for its own clock being off
    seconds_per_clue: int


class RoundView(BaseModel):
    id: uuid.UUID
    state: Literal["active", "won", "lost"]
    clue_number: int
    clues: list[str]  # revealed so far, clue 1 first
    score: float
    events: list[str]  # wrong / skip / timeout / correct, in order
    timer: TimerView


class ActionResult(BaseModel):
    round: RoundView
    correct: bool | None = None


def round_view(svc: RoundService, r: Round) -> RoundView:
    active = r.state == "active"
    return RoundView(
        id=r.id, state=r.state, clue_number=r.clue_number,
        clues=[c["text"] for c in r.clues[: r.clue_number]],
        score=float(r.score), events=[e.kind for e in r.events],
        timer=TimerView(
            deadline=svc.timer.display_deadline(r) if active else None,
            server_now=svc.clock(), seconds_per_clue=svc.settings.clue_seconds,
        ),
    )


def excerpt(evidence: str, max_words: int = EVIDENCE_EXCERPT_WORDS) -> str:
    words = evidence.split()
    return evidence if len(words) <= max_words else " ".join(words[:max_words]) + " …"


# ------------------------------------------------------------------ routes


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """Warm-up ping. Also touches the DB so a scaled-to-zero Neon compute wakes up."""
    async with request.app.state.service.sessions() as s:
        await s.execute(text("select 1"))
    return {"status": "ok"}


@router.post("/rounds", response_model=RoundView, dependencies=[rate_limited("create_round")])
async def create_round(body: CreateRound, svc: Service, token: Token) -> RoundView:
    exclude = set(body.exclude_tmdb_ids[-svc.settings.max_client_excludes:])
    r = await svc.create_round(token, Filters(decades=body.decades, language=body.language), exclude)
    return round_view(svc, r)


@router.get("/rounds/{round_id}", response_model=RoundView, dependencies=[rate_limited("play")])
async def get_round(round_id: uuid.UUID, svc: Service, token: Token) -> RoundView:
    """Current state. The client calls this when its countdown hits zero (to collect the
    server's auto-skip) and on page reload."""
    return round_view(svc, await svc.get_round(token, round_id))


@router.post("/rounds/{round_id}/guess", response_model=ActionResult, dependencies=[rate_limited("play")])
async def guess(round_id: uuid.UUID, body: GuessBody, svc: Service, token: Token) -> ActionResult:
    r, correct = await svc.act(token, round_id, "guess", body.clue_number, body.tmdb_id)
    return ActionResult(round=round_view(svc, r), correct=correct)


@router.post("/rounds/{round_id}/skip", response_model=ActionResult, dependencies=[rate_limited("play")])
async def skip(round_id: uuid.UUID, body: SkipBody, svc: Service, token: Token) -> ActionResult:
    r, _ = await svc.act(token, round_id, "skip", body.clue_number)
    return ActionResult(round=round_view(svc, r))


@router.get("/rounds/{round_id}/result", dependencies=[rate_limited("play")])
async def result(round_id: uuid.UUID, svc: Service, token: Token, tmdb: Annotated[TmdbClient, Depends(tmdb_client)]) -> dict[str, Any]:
    r = await svc.get_finished(token, round_id)
    meta = await tmdb.details(r.tmdb_id)  # live (TTL-cached): we don't store titles/posters
    events = [e.kind for e in r.events]
    return {
        "round": round_view(svc, r).model_dump(mode="json"),
        "answer": {"tmdb_id": meta.tmdb_id, "title": meta.title, "year": meta.year, "poster": meta.poster},
        "clues": [
            {"number": i, "text": c["text"], "evidence_excerpt": excerpt(c["evidence"])}
            for i, c in enumerate(r.clues, start=1)
        ],
        "share_line": scoring.share_line(events),
        "source": {"title": r.wiki_title, "url": article_url(r.wiki_title), "license": "CC BY-SA 4.0"},
    }


@router.get("/search", dependencies=[rate_limited("search")])
async def search(
    q: Annotated[str, Query(min_length=1, max_length=100)],
    tmdb: Annotated[TmdbClient, Depends(tmdb_client)],
    page: Annotated[int, Query(ge=1, le=10)] = 1,
) -> dict[str, Any]:
    """Guess autocomplete: {results, page, has_more}; the dropdown loads the next page on scroll."""
    return await tmdb.search(q, page)


@router.get("/posters", dependencies=[rate_limited("search")])
async def posters(tmdb: Annotated[TmdbClient, Depends(tmdb_client)], language: Literal["hi", "en", "both"] = "both") -> dict[str, Any]:
    """Popular posters for the setup screen's backdrop (decoration only)."""
    langs = ["en", "hi"] if language == "both" else [language]
    lists = [await tmdb.popular_posters(lang) for lang in langs]
    mixed = [u for group in zip(*lists) for u in group] if len(lists) > 1 else lists[0]
    return {"posters": mixed}


@router.get("/stats")
async def stats(svc: Service) -> dict[str, Any]:
    return await svc.stats()
