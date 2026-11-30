"""Round service: everything between the HTTP layer and the game rules.

Creating a round (POST /rounds):
  1. Upsert the anonymous player.
  2. Build the no-repeat set = this player's past rounds (server) + the ids the browser kept
     in sessionStorage (client), DECISIONS_LOG D19.
  3. Use a PREPARED round (made by the prefetcher) for the same filters if one exists and
     its movie isn't excluded. Otherwise, if a prefetch for these filters is still running,
     wait for it. Otherwise generate live.
  4. Start it (clue 1, timer starts now) and kick off a prefetch of the NEXT round.

DB sessions are kept short: generation takes seconds, and we never hold a connection (or a
row lock) while waiting on TMDB/Wikipedia/Groq.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import game
from .config import Settings
from .db import Player, Round, RoundEvent, hash_token
from .errors import ApiError, not_found, resting
from .llm.providers import QuotaExhausted
from .selection import Filters, NoRoundAvailable, PreparedRound

log = logging.getLogger(__name__)

Preparer = Callable[[Filters, set[int]], Awaitable[PreparedRound]]
CapacityCheck = Callable[[], bool]
Clock = Callable[[], datetime]

HISTORY_LIMIT = 1000


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def filters_key(f: Filters) -> str:
    return f"{','.join(f.decades)}|{f.language}"


@dataclass
class RoundService:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    preparer: Preparer
    clock: Clock = utcnow
    # "Could a clue call start right now on some free model?" Prefetches wait for this, so
    # they never take the per-minute budget a live player is about to need (B12).
    capacity: CapacityCheck = lambda: True
    prefetch_poll_seconds: float = 2.0
    prefetch_max_wait_seconds: float = 120.0
    resting_until: datetime | None = None
    _live: int = 0  # live generations in progress
    _inflight: dict[tuple[uuid.UUID, str], asyncio.Task] = field(default_factory=dict)
    _prefetch_slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(1))

    @property
    def timer(self) -> game.Timer:
        return game.Timer(self.settings.clue_seconds, self.settings.clue_grace_seconds)

    # ------------------------------------------------------------------ players & history

    async def _player_id(self, s: AsyncSession, token: str) -> uuid.UUID:
        stmt = (
            insert(Player)
            .values(id=uuid.uuid4(), token_hash=hash_token(token))
            .on_conflict_do_update(index_elements=[Player.token_hash], set_={"last_seen_at": func.now()})
            .returning(Player.id)
        )
        return (await s.execute(stmt)).scalar_one()

    async def _history(self, s: AsyncSession, player_id: uuid.UUID) -> set[int]:
        rows = await s.execute(
            select(Round.tmdb_id)
            .where(Round.player_id == player_id, Round.state != "prepared")
            .order_by(Round.created_at.desc())
            .limit(HISTORY_LIMIT)
        )
        return set(rows.scalars())

    # ------------------------------------------------------------------ generation

    def _check_resting(self) -> None:
        if self.resting_until and self.clock() < self.resting_until:
            raise resting((self.resting_until - self.clock()).total_seconds())

    async def _generate(self, filters: Filters, exclude: set[int], source: str) -> PreparedRound:
        self._check_resting()
        try:
            prepared = await self.preparer(filters, exclude)
        except QuotaExhausted as e:
            # Remember it, so we don't hammer Groq (or make players wait) until the reset.
            self.resting_until = self.clock() + timedelta(seconds=e.retry_after)
            log.warning("clue_writer_resting", extra={"retry_after": e.retry_after})
            raise resting(e.retry_after) from None
        g = prepared.generated
        log.info("round_generated", extra={
            "source": source, "tmdb_id": prepared.meta.tmdb_id, "model": g.model,
            "attempts": g.attempts, "seconds": g.seconds, "skipped": [x["reason"] for x in prepared.skipped],
        })
        return prepared

    @staticmethod
    def _row(player_id: uuid.UUID, filters: Filters, p: PreparedRound, state: str) -> Round:
        return Round(
            player_id=player_id, filters=filters.model_dump(), filters_key=filters_key(filters),
            tmdb_id=p.meta.tmdb_id, clues=[c.model_dump() for c in p.generated.clues.clues],
            wiki_title=p.plot.article_title, model=p.generated.model, gen_attempts=p.generated.attempts,
            state=state, clue_number=1, score=10, events=[],
        )

    async def _claim_prepared(self, player_id: uuid.UUID, key: str, exclude: set[int]) -> Round | None:
        """Atomically take this player's prepared round for these filters, if usable."""
        async with self.sessions() as s, s.begin():
            max_age = self.clock() - timedelta(hours=self.settings.prepared_round_max_age_hours)
            # Drop prepared rounds that can never be used: other filters, too old, or a movie
            # that is now excluded (e.g. the browser's sessionStorage says it was seen).
            await s.execute(delete(Round).where(
                Round.player_id == player_id, Round.state == "prepared",
                (Round.filters_key != key) | (Round.created_at < max_age) | Round.tmdb_id.in_(exclude or {-1}),
            ))
            r = (await s.execute(
                select(Round).where(Round.player_id == player_id, Round.state == "prepared", Round.filters_key == key)
                .order_by(Round.created_at).limit(1).with_for_update(skip_locked=True)
            )).scalar_one_or_none()
            if r is not None:
                game.start(r, self.clock())
            return r

    # ------------------------------------------------------------------ create

    async def create_round(self, token: str, filters: Filters, client_exclude: set[int]) -> Round:
        key = filters_key(filters)
        async with self.sessions() as s, s.begin():
            player_id = await self._player_id(s, token)
            exclude = await self._history(s, player_id) | client_exclude

        r = await self._claim_prepared(player_id, key, exclude)
        if r is None and (task := self._inflight.get((player_id, key))) is not None:
            # "Next movie" clicked while the prefetch is still cooking: wait for it rather
            # than spending a second LLM call (and quota) on a parallel generation.
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=45)
            except Exception:  # noqa: BLE001 - prefetch errors are logged in the task
                pass
            r = await self._claim_prepared(player_id, key, exclude)
        source = "prepared"
        if r is None:
            source = "live"
            self._live += 1
            try:
                prepared = await self._generate(filters, exclude, "live")
            except NoRoundAvailable as e:
                # e.g. {"no_plot": 2, "upstream:wikipedia HTTP 403": 3}: no secrets, and it
                # makes a production failure diagnosable from the response alone
                reasons: dict[str, int] = {}
                for x in e.skipped:
                    k = x["reason"] if x["reason"] != "upstream" else f"upstream:{x['service']} {x['detail']}"
                    reasons[k] = reasons.get(k, 0) + 1
                log.warning("no_movie_found", extra={"reasons": reasons})
                raise ApiError(503, "no_movie_found", "Couldn't find a playable movie for these filters. Try different ones.",
                               skipped=len(e.skipped), reasons=reasons) from None
            finally:
                self._live -= 1
            async with self.sessions() as s, s.begin():
                r = self._row(player_id, filters, prepared, "prepared")
                game.start(r, self.clock())
                s.add(r)
        log.info("round_started", extra={"round_id": str(r.id), "source": source, "tmdb_id": r.tmdb_id})
        self.schedule_prefetch(player_id, filters, exclude | {r.tmdb_id})
        return r

    # ------------------------------------------------------------------ prefetch

    def schedule_prefetch(self, player_id: uuid.UUID, filters: Filters, exclude: set[int]) -> None:
        key = (player_id, filters_key(filters))
        if not self.settings.prefetch_enabled or key in self._inflight:
            return
        task = asyncio.create_task(self._prefetch(player_id, filters, exclude))
        self._inflight[key] = task
        task.add_done_callback(lambda _t: self._inflight.pop(key, None))

    async def _prefetch(self, player_id: uuid.UUID, filters: Filters, exclude: set[int]) -> None:
        key = filters_key(filters)
        # One prefetch at a time per process: live requests should get LLM capacity first.
        async with self._prefetch_slots:
            try:
                async with self.sessions() as s:
                    exists = (await s.execute(select(func.count()).select_from(Round).where(
                        Round.player_id == player_id, Round.state == "prepared", Round.filters_key == key,
                        Round.tmdb_id.not_in(exclude or {-1}),
                    ))).scalar_one()
                if exists:
                    return
                # Live players first: wait until no live round is generating and a free
                # model has spare per-minute capacity.
                waited = 0.0
                while (self._live > 0 or not self.capacity()) and waited < self.prefetch_max_wait_seconds:
                    await asyncio.sleep(self.prefetch_poll_seconds)
                    waited += self.prefetch_poll_seconds
                prepared = await self._generate(filters, exclude, "prefetch")
                async with self.sessions() as s, s.begin():
                    s.add(self._row(player_id, filters, prepared, "prepared"))
            except Exception as e:  # noqa: BLE001 - a failed prefetch only means a slower next round
                log.info("prefetch_failed", extra={"error": type(e).__name__, "detail": str(e)[:200]})

    async def drain(self) -> None:
        """Wait for running prefetches (tests, graceful shutdown)."""
        if self._inflight:
            await asyncio.gather(*list(self._inflight.values()), return_exceptions=True)

    # ------------------------------------------------------------------ play

    async def _locked_round(self, s: AsyncSession, token: str, round_id: uuid.UUID) -> Round:
        # FOR UPDATE: two clicks racing on the same round are applied one after the other.
        r = (await s.execute(
            select(Round).join(Player, Player.id == Round.player_id)
            .where(Round.id == round_id, Player.token_hash == hash_token(token), Round.state != "prepared")
            .with_for_update(of=Round)
        )).scalar_one_or_none()
        if r is None:
            raise not_found()
        return r

    async def get_round(self, token: str, round_id: uuid.UUID) -> Round:
        async with self.sessions() as s, s.begin():
            r = await self._locked_round(s, token, round_id)
            game.apply_timeouts(r, self.clock(), self.timer)
            return r

    async def act(self, token: str, round_id: uuid.UUID, action: str, clue_number: int, tmdb_id: int | None = None) -> tuple[Round, bool | None]:
        """Apply a guess or skip. Returns (round, correct?) and raises ApiError on stale input."""
        async with self.sessions() as s:
            async with s.begin():
                r = await self._locked_round(s, token, round_id)
                now = self.clock()
                try:
                    if action == "guess":
                        assert tmdb_id is not None
                        correct = game.guess(r, tmdb_id, clue_number, now, self.timer)
                    else:
                        game.skip(r, clue_number, now, self.timer)
                        correct = None
                    return r, correct
                except game.RoundClosed:
                    err = ApiError(409, "round_over", "This round has already ended.")
                except game.StaleClue as e:
                    if e.timed_out:
                        err = ApiError(409, "time_up", "Time ran out on that clue before your answer arrived.",
                                       current_clue=e.current_clue)
                    else:
                        err = ApiError(409, "stale_clue", "That clue is no longer current.", current_clue=e.current_clue)
            # timeouts applied while checking are committed even though the action was refused
            raise err

    async def get_finished(self, token: str, round_id: uuid.UUID) -> Round:
        r = await self.get_round(token, round_id)
        if r.state not in ("won", "lost"):
            raise ApiError(409, "round_in_progress", "The answer is revealed only after the round ends.")
        return r

    # ------------------------------------------------------------------ stats

    async def stats(self) -> dict:
        async with self.sessions() as s:
            row = (await s.execute(select(
                func.count(Round.id),
                func.count(Round.id).filter(Round.state == "won"),
                func.avg(Round.score).filter(Round.state == "won"),
            ).where(Round.ended_at.is_not(None)))).one()
            avg_clue = (await s.execute(
                select(func.avg(RoundEvent.clue_number)).where(RoundEvent.kind == "correct")
            )).scalar_one()
        played, won, avg_score = row
        return {
            "rounds_played": played,
            "solve_rate": round(won / played, 3) if played else None,
            "avg_clue_when_solved": round(float(avg_clue), 2) if avg_clue is not None else None,
            "avg_score_when_solved": round(float(avg_score), 2) if avg_score is not None else None,
        }
