"""Shared test fixtures.

Everything here is a FICTIONAL movie with a plot written for the tests, so the repo contains
no Wikipedia text and no real catalog data. Network access is never used: TMDB, Wikipedia
and Groq are replaced with httpx.MockTransport handlers or the ScriptedProvider.
"""

from __future__ import annotations

import json
from typing import Any, Callable

import httpx
import pytest

from app.config import Settings
from app.tmdb import CastMember, MovieMeta

PLOT = (
    "Ravi Mehra is a lighthouse keeper on a remote island who hates visitors. "
    "Every morning he feeds a one-eyed cat named Biscuit and paints the lamp room. "
    "One stormy night a fishing boat crashes on the rocks and he rescues a young journalist called Asha. "
    "Asha is writing a story about smugglers who use the island to hide stolen gold. "
    "Ravi refuses to help her, but Biscuit keeps leading her to a sealed cave beneath the lighthouse. "
    "Inside the cave they find crates of gold and a radio belonging to Ravi's missing brother Karan. "
    "Karan returns with the smugglers and reveals that he faked his own death to join them. "
    "During a second storm Ravi switches off the lamp so the smugglers' ship runs aground. "
    "The police arrest Karan, and Asha's story becomes front-page news. "
    "In the final scene Ravi lets tourists visit the lighthouse, and Biscuit sleeps on the guestbook."
)


def make_meta(**overrides: Any) -> MovieMeta:
    data = dict(
        tmdb_id=4242,
        title="The Keeper of Storms",
        original_title="The Keeper of Storms",
        year=2011,
        language="hi",
        poster_path="/poster.jpg",
        cast=[
            CastMember("Arjun Kapoorwala", "Ravi Mehra"),
            CastMember("Meera Sundaram", "Asha"),
            CastMember("Kabir Mehra", "Karan Mehra"),  # surname also a character surname
        ],
        wikidata_id="Q123",
    )
    data.update(overrides)
    return MovieMeta(**data)


GOOD_CLUES = [
    ("Someone really, really does not want company.", "a lighthouse keeper on a remote island who hates visitors"),
    ("A daily routine involves feeding a pet with a missing eye.", "he feeds a one-eyed cat named Biscuit"),
    ("A bad night at sea brings an uninvited guest.", "a fishing boat crashes on the rocks"),
    ("A reporter is chasing a story about hidden treasure.", "writing a story about smugglers who use the island to hide stolen gold"),
    ("A pet turns out to be a better detective than the humans.", "Biscuit keeps leading her to a sealed cave beneath the lighthouse"),
    ("Underground, they find loot and a clue about a lost sibling.", "they find crates of gold and a radio belonging to Ravi's missing brother Karan"),
    ("Karan was never dead, he just switched careers to crime.", "he faked his own death to join them"),
    ("Ravi turns off the light so the bad guys crash.", "Ravi switches off the lamp so the smugglers' ship runs aground"),
    ("Asha gets her front-page scoop after the arrest.", "Asha's story becomes front-page news"),
    ("Arjun Kapoorwala finally opens his lighthouse to tourists.", "Ravi lets tourists visit the lighthouse"),
]


def clue_json(clues: list[tuple[str, str]] = GOOD_CLUES) -> str:
    return json.dumps({"clues": [{"text": t, "evidence": e} for t, e in clues]})


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        groq_api_key="test-groq-key",
        tmdb_api_key="test-tmdb-key",
        clue_model="model-a",
        clue_model_fallbacks=["model-b"],
    )


def mock_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))
