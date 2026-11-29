"""Round state machine and the server-authoritative clue timer (DECISIONS_LOG D14).

States:  prepared --start--> active --correct--> won
                                    --10th miss--> lost

Each clue has a deadline:  clue_shown_at + clue_seconds + grace.
Timeouts are applied LAZILY: every request that touches a round first calls
`apply_timeouts(round, now)`, which records one `timeout` event per deadline that has passed
(an auto-skip, -0.5) and moves on. The next clue's timer starts at the previous deadline,
not at "now", so a player who closes the tab for five minutes comes back to a finished round,
exactly as if the clock had kept ticking (it never pauses).

The functions here only mutate the Round object; the caller commits. `now` is always passed
in, so tests control time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from . import scoring
from .db import Round, RoundEvent

LAST_CLUE = 10


class RoundClosed(Exception):
    """The round is not active (already won/lost)."""


class StaleClue(Exception):
    """The client acted on a clue that is no longer current: the timer moved on (late guess)
    or the action was already applied (double click)."""

    def __init__(self, current_clue: int, timed_out: bool):
        super().__init__(f"current clue is {current_clue}")
        self.current_clue = current_clue
        self.timed_out = timed_out


@dataclass(frozen=True)
class Timer:
    clue_seconds: int
    grace_seconds: float

    def display_deadline(self, r: Round) -> datetime:
        """What the client counts down to (no grace)."""
        assert r.clue_shown_at is not None
        return r.clue_shown_at + timedelta(seconds=self.clue_seconds)

    def hard_deadline(self, r: Round) -> datetime:
        """After this, the clue has timed out (display deadline + network grace)."""
        return self.display_deadline(r) + timedelta(seconds=self.grace_seconds)


def start(r: Round, now: datetime) -> None:
    r.state = "active"
    r.clue_number = 1
    r.clue_shown_at = now
    r.started_at = now
    r.score = scoring.START


def _record(r: Round, kind: str, at: datetime, guessed: int | None = None) -> None:
    r.events.append(RoundEvent(kind=kind, clue_number=r.clue_number, guessed_tmdb_id=guessed, created_at=at))


def _finish(r: Round, won: bool, at: datetime) -> None:
    r.state = "won" if won else "lost"
    r.ended_at = at
    r.score = scoring.final_score([e.kind for e in r.events])


def _advance(r: Round, kind: str, at: datetime, next_shown_at: datetime) -> None:
    """Record a miss (wrong/skip/timeout) and reveal the next clue, or end the round."""
    _record(r, kind, at)
    r.score = scoring.apply(float(r.score), kind)
    if r.clue_number >= LAST_CLUE:
        _finish(r, won=False, at=at)
    else:
        r.clue_number += 1
        r.clue_shown_at = next_shown_at


def apply_timeouts(r: Round, now: datetime, timer: Timer) -> int:
    """Record every timeout that has happened by `now`. Returns how many."""
    n = 0
    while r.state == "active" and now > timer.hard_deadline(r):
        deadline = timer.hard_deadline(r)
        _advance(r, "timeout", at=deadline, next_shown_at=deadline)
        n += 1
    return n


def _check_current(r: Round, clue_number: int, timed_out: int) -> None:
    if r.state != "active":
        if timed_out:
            raise StaleClue(r.clue_number, timed_out=True)
        raise RoundClosed()
    if clue_number != r.clue_number:
        raise StaleClue(r.clue_number, timed_out=timed_out > 0)


def guess(r: Round, guessed_tmdb_id: int, clue_number: int, now: datetime, timer: Timer) -> bool:
    """Apply a guess made on `clue_number`. Returns True if correct.
    Raises StaleClue if the guess arrived after that clue's deadline."""
    timed_out = apply_timeouts(r, now, timer)
    _check_current(r, clue_number, timed_out)
    if guessed_tmdb_id == r.tmdb_id:
        _record(r, "correct", now, guessed_tmdb_id)
        _finish(r, won=True, at=now)
        return True
    _record(r, "wrong", now, guessed_tmdb_id)
    r.score = scoring.apply(float(r.score), "wrong")
    if r.clue_number >= LAST_CLUE:
        _finish(r, won=False, at=now)
    else:
        r.clue_number += 1
        r.clue_shown_at = now
    return False


def skip(r: Round, clue_number: int, now: datetime, timer: Timer) -> None:
    timed_out = apply_timeouts(r, now, timer)
    _check_current(r, clue_number, timed_out)
    _advance(r, "skip", at=now, next_shown_at=now)
