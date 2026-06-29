"""Configuration loaded from environment variables.

All values are injected at runtime (Nebari ``extraEnv`` + ``secretKeyRef`` in
production, or a local ``.env`` file in development). Nothing here is committed;
see ``.env.example`` for the contract.
"""

from __future__ import annotations

import hmac
import json
import os
from dataclasses import dataclass, field
from typing import Mapping

_TRUTHY = {"1", "true", "yes", "on"}


class ConfigError(ValueError):
    """Raised when the environment is missing or malformed."""


@dataclass(frozen=True)
class Settings:
    """Resolved runtime configuration for the shim."""

    project_endpoint: str
    agent_name: str | None = None
    agent_map: Mapping[str, str] = field(default_factory=dict)
    bind_host: str = "127.0.0.1"
    bind_port: int = 8080
    api_key: str | None = None
    trust_loopback: bool = False
    token_scope: str = "https://ai.azure.com/.default"
    api_version: str | None = None
    enable_chat_completions: bool = True
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = env if env is not None else os.environ

        project_endpoint = (env.get("FOUNDRY_PROJECT_ENDPOINT") or "").strip()
        if not project_endpoint:
            raise ConfigError(
                "FOUNDRY_PROJECT_ENDPOINT is required, e.g. "
                "https://<resource>.services.ai.azure.com/api/projects/<project>"
            )

        agent_name = (env.get("FOUNDRY_AGENT_NAME") or "").strip() or None

        raw_map = (env.get("FOUNDRY_AGENT_MAP") or "").strip()
        agent_map: dict[str, str] = {}
        if raw_map:
            try:
                parsed = json.loads(raw_map)
            except json.JSONDecodeError as exc:
                raise ConfigError(f"FOUNDRY_AGENT_MAP is not valid JSON: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ConfigError("FOUNDRY_AGENT_MAP must be a JSON object of model -> agent")
            agent_map = {str(k): str(v) for k, v in parsed.items()}

        if not agent_name and not agent_map:
            raise ConfigError(
                "Set FOUNDRY_AGENT_NAME (pinned agent) and/or FOUNDRY_AGENT_MAP "
                "(model -> agent JSON)."
            )

        bind = (env.get("SHIM_BIND") or "127.0.0.1:8080").strip()
        host, sep, port_str = bind.rpartition(":")
        if not sep:
            raise ConfigError("SHIM_BIND must be in 'host:port' form, e.g. 127.0.0.1:8080")
        try:
            bind_port = int(port_str)
        except ValueError as exc:
            raise ConfigError(f"SHIM_BIND port is not an integer: {port_str!r}") from exc
        bind_host = host or "127.0.0.1"

        api_key = (env.get("SHIM_API_KEY") or "").strip() or None
        trust_loopback = (env.get("SHIM_TRUST_LOOPBACK") or "").strip().lower() in _TRUTHY
        if not api_key and not trust_loopback:
            raise ConfigError(
                "Set SHIM_API_KEY (recommended) or SHIM_TRUST_LOOPBACK=true to accept "
                "unauthenticated loopback calls."
            )

        token_scope = (env.get("FOUNDRY_TOKEN_SCOPE") or "https://ai.azure.com/.default").strip()
        api_version = (env.get("FOUNDRY_API_VERSION") or "").strip() or None
        enable_chat = (env.get("SHIM_ENABLE_CHAT_COMPLETIONS") or "true").strip().lower() in _TRUTHY
        log_level = (env.get("SHIM_LOG_LEVEL") or "INFO").strip().upper()

        return cls(
            project_endpoint=project_endpoint,
            agent_name=agent_name,
            agent_map=agent_map,
            bind_host=bind_host,
            bind_port=bind_port,
            api_key=api_key,
            trust_loopback=trust_loopback,
            token_scope=token_scope,
            api_version=api_version,
            enable_chat_completions=enable_chat,
            log_level=log_level,
        )

    def is_authorized(self, authorization_header: str | None) -> bool:
        """Validate the inbound bearer token against the static loopback key."""
        if self.api_key is None:
            # No key configured: only reachable because trust_loopback was set.
            return True
        token = _extract_bearer(authorization_header)
        if token is None:
            return False
        return hmac.compare_digest(token, self.api_key)


def _extract_bearer(header: str | None) -> str | None:
    if not header:
        return None
    parts = header.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    # Allow a raw key without the "Bearer " prefix for convenience.
    return header.strip() or None
