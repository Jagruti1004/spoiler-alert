"""One place for "call an external JSON API politely": timeout, retries with backoff on
network errors / 429 / 5xx / non-JSON bodies, and error messages that never contain a key.

During the build TMDB once returned an empty 200 body for a valid discover request (see
DECISIONS_LOG, bugs section). Treating "body is not JSON" as retryable handles that.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)


class UpstreamError(RuntimeError):
    """An external service (TMDB, Wikipedia, Wikidata) failed after retries."""

    def __init__(self, service: str, message: str):
        super().__init__(f"{service}: {message}")
        self.service = service


async def get_json(
    client: httpx.AsyncClient,
    service: str,
    url: str,
    params: dict[str, Any] | None = None,
    retries: int = 3,
    backoff: float = 0.5,
) -> Any:
    last = "unknown error"
    for attempt in range(retries + 1):
        if attempt:
            await asyncio.sleep(backoff * 2 ** (attempt - 1))
        try:
            r = await client.get(url, params=params)
        except httpx.HTTPError as e:
            last = f"network error ({type(e).__name__})"
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last = f"HTTP {r.status_code}"
            continue
        if r.status_code >= 400:
            # 4xx other than 429 won't get better by retrying (bad id, bad key, blocked client)
            log.warning("upstream_failed", extra={"service": service, "reason": f"HTTP {r.status_code}"})
            raise UpstreamError(service, f"HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError:
            last = "response was not JSON"
            continue
    log.warning("upstream_failed", extra={"service": service, "reason": last})
    raise UpstreamError(service, last)
