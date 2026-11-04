"""Check a code snippet against a repository's rules.

Usage:
    python -m backend.check <file> --repo <name> [--no-retrieval] [--json]

Prints validated findings, or "No confident finding". Makes one paid call to
the Anthropic API per run. --no-retrieval sends the same prompt without the
retrieved code (rules and reference examples stay). Exit code 0 means the
check ran (with or without findings); 1 means it could not run; 2 means bad
arguments.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from backend.checking.model import ModelCallError, load_settings, make_client, redact
from backend.checking.pipeline import CheckError, prepare_snippet, run_check
from backend.checking.report import format_json, format_text
from backend.config import list_repositories, load_repository
from backend.indexing.search import search_repo
from backend.indexing.store import Hit


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", type=Path, help="file holding the code snippet")
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    parser.add_argument(
        "--no-retrieval", action="store_true", help="leave the retrieved code out of the prompt"
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    try:
        data = args.file.read_bytes()
    except OSError as exc:
        print(f"Could not read {args.file}: {exc.strerror or type(exc).__name__}.", file=sys.stderr)
        return 2

    try:
        prepare_snippet(data)  # fail fast, before the key or the index is touched
        repo = load_repository(args.repo)
    except CheckError as exc:
        print(f"Check failed: {exc}", file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError) as exc:  # ValueError covers invalid JSON files
        print(f"Check failed: repos/{args.repo} could not be loaded: {exc}", file=sys.stderr)
        return 1

    settings = None
    try:
        settings = load_settings()
        client = make_client(settings)

        def retriever(query: str, k: int) -> list[Hit]:
            return search_repo(args.repo, query, k)

        result = run_check(
            repo,
            data,
            settings=settings,
            client=client,
            retriever=None if args.no_retrieval else retriever,
        )
    except (CheckError, ModelCallError) as exc:
        message = redact(str(exc), settings) if settings else str(exc)
        print(f"Check failed: {message}", file=sys.stderr)
        return 1
    except Exception as exc:  # no stack trace: it could carry request details
        print(f"Check failed: unexpected {type(exc).__name__}.", file=sys.stderr)
        return 1

    print(format_json(result) if args.json else format_text(result))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
