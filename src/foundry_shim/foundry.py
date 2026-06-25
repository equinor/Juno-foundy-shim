"""Foundry agent client.

Wraps the Azure ``AIProjectClient`` + the OpenAI client it hands back, and is the
only place that knows how a Foundry **agent** is addressed: by injecting the
``agent_reference`` body extension. ``DefaultAzureCredential`` (workload identity
preferred) owns the Entra token lifecycle and refreshes transparently.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Iterator, Mapping

from .config import ConfigError, Settings

logger = logging.getLogger("foundry_shim.foundry")

# Body keys we never forward verbatim; ``model`` is mapped to an agent and
# ``stream`` is controlled by the endpoint, not the caller's body copy.
_DROPPED_KEYS = {"model", "extra_body"}


class AgentResolutionError(ConfigError):
    """Raised when an incoming request cannot be mapped to a Foundry agent."""


class FoundryClient:
    """Lazily-constructed wrapper around the project's OpenAI-compatible client."""

    def __init__(self, settings: Settings, openai_client: Any | None = None) -> None:
        self._settings = settings
        self._client = openai_client
        self._lock = threading.Lock()

    @property
    def openai(self) -> Any:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    self._client = self._build_client()
        return self._client

    def _build_client(self) -> Any:
        # Imported lazily so unit tests can run without the Azure SDKs installed
        # and so import errors surface only when a real call is attempted.
        from azure.identity import DefaultAzureCredential
        from azure.ai.projects import AIProjectClient

        logger.info("Initializing AIProjectClient for %s", self._settings.project_endpoint)
        credential = DefaultAzureCredential()
        project = AIProjectClient(
            endpoint=self._settings.project_endpoint,
            credential=credential,
        )
        kwargs: dict[str, Any] = {}
        if self._settings.api_version:
            kwargs["api_version"] = self._settings.api_version
        return project.get_openai_client(**kwargs)

    def resolve_agent(self, model: str | None) -> str:
        """Map an incoming ``model`` string to a Foundry agent name."""
        if model and model in self._settings.agent_map:
            return self._settings.agent_map[model]
        if self._settings.agent_name:
            return self._settings.agent_name
        if model:
            # No pinned agent and no map entry: treat the model string as the
            # agent name directly. Useful when each persona == one agent.
            return model
        raise AgentResolutionError(
            "Could not resolve an agent: request had no 'model' and no "
            "FOUNDRY_AGENT_NAME is configured."
        )

    def _prepare(self, payload: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        body = {k: v for k, v in payload.items() if k not in _DROPPED_KEYS}
        agent = self.resolve_agent(payload.get("model"))

        extra_body: dict[str, Any] = dict(payload.get("extra_body") or {})
        # The caller may not override agent_reference; the shim owns it.
        extra_body["agent_reference"] = {"name": agent, "type": "agent_reference"}
        return body, extra_body

    def create_response(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Non-streaming Responses call. Returns a JSON-serializable dict."""
        body, extra_body = self._prepare(payload)
        body.pop("stream", None)
        result = self.openai.responses.create(extra_body=extra_body, **body)
        return _to_dict(result)

    def stream_response(self, payload: Mapping[str, Any]) -> Iterator[bytes]:
        """Streaming Responses call. Yields raw SSE bytes for passthrough."""
        body, extra_body = self._prepare(payload)
        body["stream"] = True
        with self.openai.responses.with_streaming_response.create(
            extra_body=extra_body, **body
        ) as response:
            for chunk in response.iter_bytes():
                if chunk:
                    yield chunk

    def create_chat_completion(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Non-streaming Chat Completions call (best-effort compatibility)."""
        body, extra_body = self._prepare(payload)
        body.pop("stream", None)
        result = self.openai.chat.completions.create(extra_body=extra_body, **body)
        return _to_dict(result)

    def stream_chat_completion(self, payload: Mapping[str, Any]) -> Iterator[bytes]:
        """Streaming Chat Completions call. Yields raw SSE bytes for passthrough."""
        body, extra_body = self._prepare(payload)
        body["stream"] = True
        with self.openai.chat.completions.with_streaming_response.create(
            extra_body=extra_body, **body
        ) as response:
            for chunk in response.iter_bytes():
                if chunk:
                    yield chunk


def _to_dict(result: Any) -> dict[str, Any]:
    if hasattr(result, "model_dump"):
        return result.model_dump()
    if isinstance(result, dict):
        return result
    if hasattr(result, "to_dict"):
        return result.to_dict()
    raise TypeError(f"Cannot serialize Foundry response of type {type(result)!r}")
