"""One error shape for every failure:  {"error": {"code": "...", "message": "...", ...extra}}

The frontend switches on `code`, never on message text.
"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None, **extra: Any):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}
        self.extra = extra

    def body(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, **self.extra}}


def not_found() -> ApiError:
    return ApiError(404, "round_not_found", "No such round for this player.")


def resting(retry_after: float) -> ApiError:
    secs = max(1, int(retry_after))
    return ApiError(
        503, "clue_writer_resting",
        "The clue writer is resting. Come back soon!",
        headers={"Retry-After": str(secs)},
        retry_after_seconds=secs,
    )
