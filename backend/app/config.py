"""All tunables in one place. Values come from environment variables / backend/.env.

Secrets (`groq_api_key`, `tmdb_api_key`) are SecretStr so they never show up in a repr,
a log line or an error message by accident.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent

DECADES: dict[str, tuple[str, str]] = {
    "1990s": ("1990-01-01", "1999-12-31"),
    "2000s": ("2000-01-01", "2009-12-31"),
    "2010s": ("2010-01-01", "2019-12-31"),
    "2020s": ("2020-01-01", "2029-12-31"),
}
LANGUAGES = {"hi", "en"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # --- secrets
    groq_api_key: SecretStr | None = None
    tmdb_api_key: SecretStr | None = None

    # --- movie selection
    # "Well-known" = at least this many TMDB votes. Hindi films get far fewer votes on TMDB,
    # so they need a much lower bar to have a usable pool (see DECISIONS_LOG D8).
    min_votes_en: int = 3000
    min_votes_hi: int = 250
    top_n: int = 100  # pick randomly among the N most popular matches (5 discover pages)
    min_plot_words: int = 150
    max_plot_words: int = 900  # longer plots are trimmed to save LLM tokens
    max_movie_attempts: int = 5  # movies tried per round before giving up

    # --- clue generation
    clue_model: str = "openai/gpt-oss-120b"
    # free models tried in order when the previous one's quota is exhausted. Never paid.
    clue_model_fallbacks: list[str] = ["openai/gpt-oss-20b"]
    clue_temperature: float = 0.8
    # Completion budget. Also used by the throttle's token estimate, so too high = needless
    # waiting under the 8K tokens/min free limit (DECISIONS_LOG D9).
    clue_max_tokens: int = 2500
    groq_rpm: int = 30
    groq_tpm: int = 8000

    # --- gameplay
    clue_seconds: int = 30
    clue_grace_seconds: float = 2.0
    max_client_excludes: int = 500  # cap on sessionStorage "seen" ids accepted per request

    # --- database / api
    database_url: str = "postgresql+asyncpg://localhost/spoiler_alert"
    cors_origins: list[str] = ["http://localhost:3000"]
    # Behind Render's proxy the client IP is the first X-Forwarded-For hop. Only trust that
    # header when we know a proxy sets it (otherwise anyone could spoof their IP).
    trust_forwarded_for: bool = False
    prefetch_enabled: bool = True
    prepared_round_max_age_hours: int = 12

    # --- rate limits: (requests, per seconds)
    rl_create_round: tuple[int, int] = (12, 60)
    rl_play: tuple[int, int] = (120, 60)
    rl_search: tuple[int, int] = (90, 60)
    rl_ip_multiplier: int = 3  # an IP (e.g. a shared office NAT) gets 3x a single player's budget

    # --- http
    http_timeout: float = 10.0
    cache_ttl_seconds: int = 600
    user_agent: str = "SpoilerAlert/0.1 (educational movie guessing game)"


@lru_cache
def get_settings() -> Settings:
    return Settings()
