"""FastAPI app factory.

    uv run uvicorn app.main:app --reload

`create_app()` builds the real dependencies (DB engine, TMDB/Wikipedia/Groq clients) in the
lifespan. Tests pass their own `service`/`tmdb` objects instead, so no network is touched.
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import router
from .config import Settings, get_settings
from .db import make_engine, make_sessionmaker
from .errors import ApiError
from .http import UpstreamError
from .llm.providers import GroqProvider
from .logging_setup import setup_logging
from .ratelimit import RateLimiter
from .rounds import RoundService
from .selection import prepare_round
from .tmdb import TmdbClient
from .wikipedia import WikipediaClient

log = logging.getLogger("app.access")


def create_app(settings: Settings | None = None, service: RoundService | None = None, tmdb: TmdbClient | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = None
        if service is None:
            setup_logging()
            engine = make_engine(settings.database_url)
            app.state.tmdb = tmdb or TmdbClient(settings)
            wiki = WikipediaClient(settings)
            key = settings.groq_api_key.get_secret_value() if settings.groq_api_key else ""
            provider = GroqProvider(key, rpm=settings.groq_rpm, tpm=settings.groq_tpm)

            async def preparer(filters, exclude):
                return await prepare_round(filters, exclude, app.state.tmdb, wiki, provider, settings)

            models = [settings.clue_model, *settings.clue_model_fallbacks]
            est_tokens = 2000 + settings.clue_max_tokens  # typical prompt + completion budget

            def capacity() -> bool:
                return any(provider.has_capacity(m, est_tokens) for m in models)

            app.state.service = RoundService(settings, make_sessionmaker(engine), preparer, capacity=capacity)
        else:
            app.state.service = service
            app.state.tmdb = tmdb
        yield
        await app.state.service.drain()
        if engine is not None:
            await engine.dispose()

    app = FastAPI(title="Spoiler Alert API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    if service is not None:  # tests: available even when the ASGI lifespan isn't run
        app.state.service, app.state.tmdb = service, tmdb
    app.state.limiter = RateLimiter()
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"],
        allow_headers=["content-type", "x-player-token"], max_age=3600,
    )

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        log.info("request", extra={
            "rid": rid, "method": request.method, "path": request.url.path,  # path only: no query strings
            "status": response.status_code, "ms": round((time.perf_counter() - started) * 1000, 1),
        })
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return JSONResponse(e.body(), status_code=e.status, headers=e.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in err["loc"][1:]), "message": err["msg"]} for err in e.errors()]
        return JSONResponse({"error": {"code": "invalid_request", "message": "Invalid request.", "details": details}}, status_code=422)

    @app.exception_handler(UpstreamError)
    async def upstream(_: Request, e: UpstreamError):
        return JSONResponse({"error": {"code": "upstream_unavailable", "message": f"{e.service} is not responding. Please try again.",
                                       "service": e.service}}, status_code=502)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception):
        logging.getLogger("app").exception("unhandled_error")
        return JSONResponse({"error": {"code": "internal_error", "message": "Something went wrong on our side."}}, status_code=500)

    app.include_router(router)
    return app


app = create_app()
