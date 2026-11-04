"""Start the ContextGuard API on this computer only.

Usage:
    python -m backend.api [--port 8000]

Listens on 127.0.0.1, never on all interfaces. Loads the repository configs,
rules, embedding model and code index once, then serves the web interface
(the Vite dev server forwards /api to this address).
"""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from backend.api.app import create_app
from backend.api.services import load_services

HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="default 8000")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    print("Loading repositories, rules, the embedding model and the code index...", flush=True)
    try:
        services = load_services()
    except (KeyError, OSError, ValueError) as exc:
        print(f"Startup failed: a file under repos/ could not be loaded: {exc}", file=sys.stderr)
        return 1
    if not services.repos:
        print("Startup failed: no folder with a config.json under repos/.", file=sys.stderr)
        return 1

    for service in services.repos.values():
        rules = len(service.repository.rules.rules)
        if service.searcher is not None:
            index = f"index ready, {service.searcher.chunk_count:,} chunks"
        else:
            index = f"index NOT ready: {service.index_error}"
        print(f"  {service.name}: {rules} rules, {index}")
    if services.settings is None:
        print(f"  model: not configured ({services.settings_error}) Checks will fail until it is.")
    else:
        print(f"  model: {services.settings.model}")
    print(f"Serving on http://{HOST}:{args.port}  (stop with Ctrl+C)", flush=True)

    uvicorn.run(
        create_app(services),
        host=HOST,
        port=args.port,
        access_log=False,  # SafetyMiddleware logs one metadata line per request
        server_header=False,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
