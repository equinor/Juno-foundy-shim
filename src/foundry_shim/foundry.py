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

# Body keys we never forward verbatim. ``extra_body`` is unwrapped by the shim
# and ``client_metadata`` is emitted by some clients (e.g. Codex) but rejected
# by Responses.create(); drop both regardless of mode.
_ALWAYS_DROPPED = {"extra_body", "client_metadata"}

# Keys owned by the Foundry **agent** and forbidden alongside an
# ``agent_reference`` ("Not allowed when agent is specified."): the served model
# is fixed by the agent, and ``instructions``/``tools`` come from the agent's own
# config. These are dropped only in agent mode; in model-passthrough mode they
# are forwarded so client-side (e.g. Jupyter) MCP tools work.
_AGENT_DROPPED = {"model", "instructions", "tools"}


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
        # Pin base_url explicitly. Per the azure-ai-projects contract the default
        # is "{endpoint}/openai/v1", but some SDK builds leave it unset, which
        # yields a client that POSTs to a bare "/responses" (httpx then raises
        # "Request URL is missing an 'http://' or 'https://' protocol"). Passing
        # base_url through to the OpenAI constructor is a documented override and
        # makes the target deterministic across SDK versions.
        base_url = self._settings.openai_base_url
        if base_url:
            kwargs.setdefault("base_url", base_url)
        client = project.get_openai_client(**kwargs)
        logger.info("OpenAI client base_url=%s", getattr(client, "base_url", "<unknown>"))
        return client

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
        # Drop control/unknown keys and any null-valued fields. Some clients
        # (e.g. Codex) send keys like ``reasoning: null``; Foundry rejects a null
        # where it expects an object, so omit them entirely rather than forward.
        use_agent = self._settings.use_agent
        dropped = _ALWAYS_DROPPED | _AGENT_DROPPED if use_agent else _ALWAYS_DROPPED
        body = {
            k: v
            for k, v in payload.items()
            if k not in dropped and v is not None
        }
        extra_body: dict[str, Any] = dict(payload.get("extra_body") or {})

        if use_agent:
            agent = self.resolve_agent(payload.get("model"))
            # The caller may not override agent_reference; the shim owns it.
            ref: dict[str, Any] = {"name": agent, "type": "agent_reference"}
            if self._settings.agent_version:
                ref["version"] = self._settings.agent_version
            extra_body["agent_reference"] = ref
            logger.debug(
                "Foundry call (agent): agent=%s version=%s body_keys=%s",
                agent,
                self._settings.agent_version,
                sorted(body),
            )
        else:
            # Model-passthrough: talk to a plain deployment so client-side tools
            # (Jupyter MCP) flow through. Pin the deployment name if configured;
            # otherwise forward the caller's ``model`` as-is.
            if self._settings.model_deployment:
                body["model"] = self._settings.model_deployment
            logger.debug(
                "Foundry call (model): model=%s body_keys=%s",
                body.get("model"),
                sorted(body),
            )
        if logger.isEnabledFor(logging.DEBUG):
            import json

            try:
                logger.debug(
                    "Outbound body=%s extra_body=%s",
                    json.dumps(body, default=str)[:8000],
                    json.dumps(extra_body, default=str)[:8000],
                )
            except Exception:  # noqa: BLE001
                logger.debug("Outbound body=%r extra_body=%r", body, extra_body)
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
