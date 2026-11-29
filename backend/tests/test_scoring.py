import pytest

from app.scoring import START, apply, final_score, replay, share_line


@pytest.mark.parametrize(
    "events, expected",
    [
        (["correct"], 10.0),  # correct on clue 1
        (["skip", "correct"], 9.5),
        (["wrong", "correct"], 9.0),
        (["timeout", "correct"], 9.5),  # a timeout costs the same as a skip
        (["skip", "wrong", "correct"], 8.5),
    ],
)
def test_examples_from_the_brief(events, expected):
    assert final_score(events) == expected


def test_score_never_goes_below_zero():
    assert replay(["wrong"] * 12) == 0.0
    assert apply(0.4, "skip") == 0.0


def test_round_without_correct_guess_scores_zero():
    assert final_score(["skip"] * 10) == 0.0
    assert final_score(["wrong"] * 9 + ["timeout"]) == 0.0


def test_correct_does_not_change_remaining_points():
    assert apply(7.5, "correct") == 7.5
    assert replay([]) == START


def test_share_line():
    assert share_line(["skip", "wrong", "correct"]) == "🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts"
    assert share_line(["skip"] * 10).endswith("· 0 pts")
