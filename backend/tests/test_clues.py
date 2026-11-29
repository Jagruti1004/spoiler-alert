import json

import pytest

from app.clues import CluesRejected, generate_clues
from app.llm.providers import QuotaExhausted, ScriptedProvider

from .conftest import GOOD_CLUES, PLOT, clue_json, make_meta

BAD = list(GOOD_CLUES)
BAD[3] = ("A reporter chases a story about a storm of gold.", "a story about pirates and silver")  # title word + fake quote


async def test_passes_first_time(settings):
    p = ScriptedProvider([clue_json()])
    g = await generate_clues(p, settings, make_meta(), PLOT)
    assert g.attempts == 1 and g.failures == [] and g.model == "model-a"
    assert len(g.clues.clues) == 10
    # the prompt tells the model what to avoid
    user = p.calls[0]["messages"][1]["content"]
    assert "BANNED WORDS: keeper, storm" in user and "Arjun Kapoorwala as Ravi Mehra" in user
    assert p.calls[0]["schema"] is not None  # structured output requested


async def test_repair_retry_includes_the_errors(settings):
    p = ScriptedProvider([clue_json(BAD), clue_json()])
    g = await generate_clues(p, settings, make_meta(), PLOT)
    assert g.attempts == 2
    assert {v.code for v in g.failures} == {"title", "evidence"}
    repair = p.calls[1]["messages"]
    assert repair[-2]["role"] == "assistant"  # the model sees its own bad reply
    assert "clue 4" in repair[-1]["content"] and "closest plot sentence" in repair[-1]["content"]


async def test_fails_twice_raises(settings):
    p = ScriptedProvider([clue_json(BAD), clue_json(BAD)])
    with pytest.raises(CluesRejected) as e:
        await generate_clues(p, settings, make_meta(), PLOT)
    assert len(e.value.failures) == 2


async def test_invalid_json_counts_as_a_failed_attempt(settings):
    p = ScriptedProvider(["not json at all", json.dumps({"wrong": "shape"})])
    with pytest.raises(CluesRejected) as e:
        await generate_clues(p, settings, make_meta(), PLOT)
    assert {v.code for v in e.value.failures[0]} == {"bad_json"}


async def test_quota_exhausted_falls_back_to_next_free_model(settings):
    p = ScriptedProvider([QuotaExhausted("out", 900), clue_json()])
    g = await generate_clues(p, settings, make_meta(), PLOT)
    assert g.model == "model-b"
    assert [c["model"] for c in p.calls] == ["model-a", "model-b"]


async def test_all_models_exhausted_reports_shortest_wait(settings):
    p = ScriptedProvider([QuotaExhausted("a", 900), QuotaExhausted("b", 300)])
    with pytest.raises(QuotaExhausted) as e:
        await generate_clues(p, settings, make_meta(), PLOT)
    assert e.value.retry_after == 300


async def test_routes_to_free_model_with_spare_capacity(settings):
    p = ScriptedProvider([clue_json()], busy_models={"model-a"})
    g = await generate_clues(p, settings, make_meta(), PLOT)
    assert g.model == "model-b"


async def test_repair_retry_stays_on_the_model_that_answered(settings):
    p = ScriptedProvider([clue_json(BAD), clue_json()], busy_models={"model-a"})
    await generate_clues(p, settings, make_meta(), PLOT)
    assert [c["model"] for c in p.calls] == ["model-b", "model-b"]
