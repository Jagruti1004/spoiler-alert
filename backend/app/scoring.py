"""Scoring rules, as pure functions (DECISIONS_LOG D12).

Start at 10. Wrong guess -1, skip -0.5, timeout = skip (-0.5). Never below 0.
A correct guess scores the points remaining. A round that ends without a correct guess
(clue 10 wrong / skipped / timed out) scores 0.
"""

from __future__ import annotations

from enum import Enum

START = 10.0
PENALTY = {"wrong": 1.0, "skip": 0.5, "timeout": 0.5}
EMOJI = {"wrong": "❌", "skip": "⏭️", "timeout": "⏰", "correct": "✅"}


class Event(str, Enum):
    WRONG = "wrong"
    SKIP = "skip"
    TIMEOUT = "timeout"
    CORRECT = "correct"


def apply(score: float, event: Event | str) -> float:
    """Points remaining after an event. Correct guesses don't change the score."""
    event = Event(event)
    if event is Event.CORRECT:
        return score
    return max(0.0, round(score - PENALTY[event.value], 2))


def replay(events: list[Event | str]) -> float:
    score = START
    for e in events:
        score = apply(score, e)
    return score


def final_score(events: list[Event | str]) -> float:
    """Score for a finished round: points remaining if the last event is correct, else 0."""
    if events and Event(events[-1]) is Event.CORRECT:
        return replay(events)
    return 0.0


def fmt_points(points: float) -> str:
    return f"{points:g}"


def share_line(events: list[Event | str]) -> str:
    """e.g. '🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts'"""
    events = [Event(e) for e in events]
    trail = "".join(EMOJI[e.value] for e in events)
    if events and events[-1] is Event.CORRECT:
        clue = sum(1 for e in events if e is not Event.CORRECT) + 1
        return f"🎬 Spoiler Alert — got it on clue {clue} {trail} · {fmt_points(final_score(events))} pts"
    return f"🎬 Spoiler Alert — stumped after 10 clues {trail} · 0 pts"
