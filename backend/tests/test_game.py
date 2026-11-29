"""Pure state-machine tests: no DB, no HTTP. Time is passed in explicitly."""

from datetime import datetime, timedelta, timezone

import pytest

from app import game
from app.db import Round

T0 = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
TIMER = game.Timer(clue_seconds=30, grace_seconds=2)


def new_round() -> Round:
    r = Round(tmdb_id=42, clues=[{"text": f"c{i}", "evidence": "e"} for i in range(1, 11)], events=[])
    game.start(r, T0)
    return r


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def test_correct_on_clue_one_scores_ten():
    r = new_round()
    assert game.guess(r, 42, 1, at(5), TIMER) is True
    assert (r.state, float(r.score), r.ended_at) == ("won", 10.0, at(5))


def test_skip_wrong_correct_sequence():
    r = new_round()
    game.skip(r, 1, at(3), TIMER)
    assert game.guess(r, 7, 2, at(6), TIMER) is False
    assert game.guess(r, 42, 3, at(9), TIMER) is True
    assert [e.kind for e in r.events] == ["skip", "wrong", "correct"]
    assert [e.clue_number for e in r.events] == [1, 2, 3]
    assert float(r.score) == 8.5


def test_actions_reset_the_clue_timer():
    r = new_round()
    game.skip(r, 1, at(20), TIMER)
    assert r.clue_shown_at == at(20)
    assert TIMER.display_deadline(r) == at(50)


def test_timeout_auto_skips_after_deadline_plus_grace():
    r = new_round()
    assert game.apply_timeouts(r, at(31.9), TIMER) == 0  # inside the 2 s grace
    assert game.apply_timeouts(r, at(32.1), TIMER) == 1
    assert (r.clue_number, float(r.score), r.events[0].kind) == (2, 9.5, "timeout")
    # the next clue's timer started at the previous deadline, not "now"
    assert r.clue_shown_at == at(32)


def test_several_missed_deadlines_chain():
    r = new_round()
    assert game.apply_timeouts(r, at(32 * 3 + 1), TIMER) == 3
    assert r.clue_number == 4 and float(r.score) == 8.5


def test_clock_never_pauses_absent_player_loses_the_round():
    r = new_round()
    game.apply_timeouts(r, at(3600), TIMER)
    assert r.state == "lost" and float(r.score) == 0
    assert [e.kind for e in r.events] == ["timeout"] * 10


def test_timeout_on_clue_ten_ends_the_round():
    r = new_round()
    for n in range(1, 10):
        game.skip(r, n, at(n), TIMER)
    assert r.clue_number == 10
    game.apply_timeouts(r, at(9 + 33), TIMER)
    assert r.state == "lost" and r.events[-1].kind == "timeout" and r.events[-1].clue_number == 10


def test_late_guess_is_rejected_and_reported_as_timeout():
    r = new_round()
    with pytest.raises(game.StaleClue) as e:
        game.guess(r, 42, 1, at(33), TIMER)  # deadline 30 + grace 2 = 32
    assert e.value.timed_out and e.value.current_clue == 2
    assert r.state == "active" and [x.kind for x in r.events] == ["timeout"]


def test_guess_within_grace_is_accepted():
    r = new_round()
    assert game.guess(r, 42, 1, at(31.5), TIMER) is True


def test_double_click_is_stale_not_double_counted():
    r = new_round()
    game.skip(r, 1, at(2), TIMER)
    with pytest.raises(game.StaleClue) as e:
        game.skip(r, 1, at(2.1), TIMER)
    assert not e.value.timed_out
    assert len(r.events) == 1


def test_wrong_guess_on_clue_ten_loses():
    r = new_round()
    for n in range(1, 10):
        game.skip(r, n, at(n), TIMER)
    assert game.guess(r, 7, 10, at(12), TIMER) is False
    assert r.state == "lost" and float(r.score) == 0


def test_actions_on_finished_round():
    r = new_round()
    game.guess(r, 42, 1, at(1), TIMER)
    with pytest.raises(game.RoundClosed):
        game.skip(r, 1, at(2), TIMER)
