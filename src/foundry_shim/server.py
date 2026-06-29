"""Server entry point: ``foundry-shim`` console script."""

from __future__ import annotations

import logging
import sys

from .config import ConfigError, Settings


def main(argv: list[str] | None = None) -> int:  # noqa: ARG001 - reserved for future flags
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"[foundry-shim] configuration error: {exc}", file=sys.stderr)
        return 2

    level = getattr(logging, settings.log_level, logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if settings.log_file:
        try:
            handlers.append(logging.FileHandler(settings.log_file))
        except OSError as exc:
            print(f"[foundry-shim] cannot open log file {settings.log_file}: {exc}", file=sys.stderr)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )

    # Imported here so a config error exits before pulling in the web stack.
    import uvicorn

    from .app import create_app

    app = create_app(settings)
    logging.getLogger("foundry_shim").info(
        "Starting Foundry Agent Shim on %s:%s (chat_completions=%s, log_file=%s)",
        settings.bind_host,
        settings.bind_port,
        settings.enable_chat_completions,
        settings.log_file,
    )
    uvicorn.run(
        app,
        host=settings.bind_host,
        port=settings.bind_port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
