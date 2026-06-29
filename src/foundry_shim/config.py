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
from pathlib import Path
from typing import Mapping

_TRUTHY = {"1", "true", "yes", "on"}


def _clean(value: str | None) -> str:
    """Normalize an env value: strip whitespace, then one layer of matching
    surrounding quotes.

    Some injection paths (k8s ``extraEnv``, a quoted ``.env`` line read by a
    shell, etc.) deliver values with literal quote characters still attached,
    e.g. ``'https://host/...'`` or ``"GPT5-Juno"``. Left in place those quotes
    corrupt URLs (the OpenAI client then sees a base_url with no scheme) and
    agent names. Strip a single matching pair so the value is always usable.
    """
    if value is None:
        return ""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    return value


class ConfigError(ValueError):
    """Raised when the environment is missing or malformed."""


def load_dotenv(path: str | os.PathLike[str] | None = None) -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ.

    No dependency on python-dotenv. Existing env vars always win, so Nebari
    ``extraEnv`` overrides any file. Lines starting with ``#`` and blanks are
    skipped; surrounding quotes are stripped. Missing files are ignored.
    """
    candidate = Path(path) if path else Path(os.environ.get("SHIM_ENV_FILE", ".env"))
    if not candidate.is_file():
        return
    for raw in candidate.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    """Resolved runtime configuration for the shim."""

    project_endpoint: str
    agent_name: str | None = None
    agent_version: str | None = None
    agent_map: Mapping[str, str] = field(default_factory=dict)
    use_agent: bool = True
    model_deployment: str | None = None
    bind_host: str = "127.0.0.1"
    bind_port: int = 8080
    api_key: str | None = None
    trust_loopback: bool = False
    token_scope: str = "https://ai.azure.com/.default"
    api_version: str | None = None
    enable_chat_completions: bool = True
    log_level: str = "INFO"
    log_file: str | None = None

    _openai_base_url: str | None = None

    @property
    def openai_base_url(self) -> str:
        """Base URL for the OpenAI-compatible endpoint.

        Defaults to ``{project_endpoint}/openai/v1`` (the azure-ai-projects
        contract). Set ``FOUNDRY_OPENAI_BASE_URL`` to override entirely.
        """
        if self._openai_base_url:
            return self._openai_base_url
        return f"{self.project_endpoint.rstrip('/')}/openai/v1"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        if env is None:
            load_dotenv()
        env = env if env is not None else os.environ

        project_endpoint = _clean(env.get("FOUNDRY_PROJECT_ENDPOINT"))
        if not project_endpoint:
            raise ConfigError(
                "FOUNDRY_PROJECT_ENDPOINT is required, e.g. "
                "https://<resource>.services.ai.azure.com/api/projects/<project>"
            )

        agent_name = _clean(env.get("FOUNDRY_AGENT_NAME")) or None
        agent_version = _clean(env.get("FOUNDRY_AGENT_VERSION")) or None
        use_agent = _clean(env.get("FOUNDRY_USE_AGENT") or "true").lower() in _TRUTHY
        model_deployment = _clean(env.get("FOUNDRY_MODEL")) or None

        raw_map = _clean(env.get("FOUNDRY_AGENT_MAP"))
        agent_map: dict[str, str] = {}
        if raw_map:
            try:
                parsed = json.loads(raw_map)
            except json.JSONDecodeError as exc:
                raise ConfigError(f"FOUNDRY_AGENT_MAP is not valid JSON: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ConfigError("FOUNDRY_AGENT_MAP must be a JSON object of model -> agent")
            agent_map = {str(k): str(v) for k, v in parsed.items()}

        if use_agent and not agent_name and not agent_map:
            raise ConfigError(
                "Set FOUNDRY_AGENT_NAME (pinned agent) and/or FOUNDRY_AGENT_MAP "
                "(model -> agent JSON). To talk to a plain model deployment "
                "instead (required for client-side/Jupyter MCP tools), set "
                "FOUNDRY_USE_AGENT=false and FOUNDRY_MODEL=<deployment-name>."
            )

        bind = _clean(env.get("SHIM_BIND")) or "127.0.0.1:8080"
        host, sep, port_str = bind.rpartition(":")
        if not sep:
            raise ConfigError("SHIM_BIND must be in 'host:port' form, e.g. 127.0.0.1:8080")
        try:
            bind_port = int(port_str)
        except ValueError as exc:
            raise ConfigError(f"SHIM_BIND port is not an integer: {port_str!r}") from exc
        bind_host = host or "127.0.0.1"

        api_key = _clean(env.get("SHIM_API_KEY")) or None
        trust_loopback = _clean(env.get("SHIM_TRUST_LOOPBACK")).lower() in _TRUTHY
        if not api_key and not trust_loopback:
            raise ConfigError(
                "Set SHIM_API_KEY (recommended) or SHIM_TRUST_LOOPBACK=true to accept "
                "unauthenticated loopback calls."
            )

        token_scope = _clean(env.get("FOUNDRY_TOKEN_SCOPE")) or "https://ai.azure.com/.default"
        api_version = _clean(env.get("FOUNDRY_API_VERSION")) or None
        enable_chat = _clean(env.get("SHIM_ENABLE_CHAT_COMPLETIONS") or "true").lower() in _TRUTHY
        log_level = (_clean(env.get("SHIM_LOG_LEVEL")) or "INFO").upper()
        log_file = _clean(env.get("SHIM_LOG_FILE")) or "/tmp/foundry-shim.log"
        openai_base_url = _clean(env.get("FOUNDRY_OPENAI_BASE_URL")) or None

        return cls(
            project_endpoint=project_endpoint,
            agent_name=agent_name,
            agent_version=agent_version,
            agent_map=agent_map,
            use_agent=use_agent,
            model_deployment=model_deployment,
            bind_host=bind_host,
            bind_port=bind_port,
            api_key=api_key,
            trust_loopback=trust_loopback,
            token_scope=token_scope,
            api_version=api_version,
            enable_chat_completions=enable_chat,
            log_level=log_level,
            log_file=log_file,
            _openai_base_url=openai_base_url,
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
