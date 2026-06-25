"""Foundry Agent Shim.

A small loopback OpenAI-compatible HTTP service that translates a standard
``/v1/responses`` (and optional ``/v1/chat/completions``) request into an Azure
Foundry **agent** call by injecting the ``agent_reference`` body extension and
authenticating with refreshed Entra tokens.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .config import Settings

__all__ = ["Settings", "__version__"]
