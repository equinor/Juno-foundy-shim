"""FastAPI application exposing the loopback OpenAI-compatible surface."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import __version__
from .config import Settings
from .foundry import AgentResolutionError, FoundryClient

logger = logging.getLogger("foundry_shim.app")

_SSE_MEDIA_TYPE = "text/event-stream"


def create_app(settings: Settings | None = None, client: FoundryClient | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    client = client or FoundryClient(settings)

    app = FastAPI(title="Foundry Agent Shim", version=__version__)
    app.state.settings = settings
    app.state.client = client

    def require_auth(request: Request) -> None:
        if not settings.is_authorized(request.headers.get("authorization")):
            raise HTTPException(status_code=401, detail="Invalid or missing API key.")

    async def read_payload(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception as exc:  # noqa: BLE001 - any decode failure is a 400
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Request body must be a JSON object.")
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "Inbound %s body: %s",
                request.url.path,
                _safe_json(payload),
            )
        return payload

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/v1/responses")
    async def responses(request: Request) -> Any:
        require_auth(request)
        payload = await read_payload(request)
        if payload.get("stream"):
            return StreamingResponse(
                _guard_stream(client.stream_response, payload),
                media_type=_SSE_MEDIA_TYPE,
            )
        return _call(client.create_response, payload)

    if settings.enable_chat_completions:

        @app.post("/v1/chat/completions")
        async def chat_completions(request: Request) -> Any:
            require_auth(request)
            payload = await read_payload(request)
            if payload.get("stream"):
                return StreamingResponse(
                    _guard_stream(client.stream_chat_completion, payload),
                    media_type=_SSE_MEDIA_TYPE,
                )
            return _call(client.create_chat_completion, payload)

    return app


def _call(func: Any, payload: dict[str, Any]) -> JSONResponse:
    try:
        return JSONResponse(content=func(payload))
    except AgentResolutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        status, detail = _map_upstream_error(exc)
        raise HTTPException(status_code=status, detail=detail) from exc


def _guard_stream(func: Any, payload: dict[str, Any]):
    """Wrap a streaming generator so startup errors become a clean SSE error."""
    try:
        iterator = func(payload)
        first = next(iterator, None)
    except AgentResolutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        status, detail = _map_upstream_error(exc)
        raise HTTPException(status_code=status, detail=detail) from exc

    def generator():
        if first is not None:
            yield first
        yield from iterator

    return generator()


def _map_upstream_error(exc: Exception) -> tuple[int, str]:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status, str(getattr(exc, "message", exc) or exc)
    logger.exception("Upstream Foundry call failed")
    return 502, f"Upstream Foundry error: {exc}"
