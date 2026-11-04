"""Search a built index, for sanity checks.

Usage:
    python -m backend.indexing.search --repo <name> --query "<code or text>" [-k 5]
    python -m backend.indexing.search --repo <name> --query-file snippet.py [-k 5]

Prints one line per hit: file:start-end, kind, name, score (cosine, higher is closer).
Runs fully offline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from backend.config import INDEX_DIR, REPOS_DIR, list_repositories, load_config
from backend.indexing.embedder import Embedder, ModelNotDownloaded, SentenceTransformerEmbedder
from backend.indexing.store import Hit, IndexNotFound, index_dir, load_index, search_vectors


class SearchError(RuntimeError):
    pass


def search_repo(
    name: str,
    query: str,
    k: int = 5,
    repos_dir: Path = REPOS_DIR,
    index_base: Path = INDEX_DIR,
    embedder: Embedder | None = None,
) -> list[Hit]:
    config = load_config(name, repos_dir)
    if config.embedding is None:
        raise SearchError(f"repos/{name}/config.json has no 'embedding' section.")
    try:
        loaded = load_index(index_dir(name, index_base))
    except IndexNotFound as exc:
        raise SearchError(f"{exc} Run `python -m backend.indexing.build --repo {name}`.") from exc

    built = loaded.meta
    if built["pinned_commit"] != config.pinned_commit:
        raise SearchError("The index was built for a different pinned commit. Rebuild it.")
    if (built["embedding"]["model"], built["embedding"]["revision"]) != (
        config.embedding.model,
        config.embedding.revision,
    ):
        raise SearchError("The index was built with a different embedding model. Rebuild it.")

    if embedder is None:
        try:
            embedder = SentenceTransformerEmbedder(config.embedding)
        except ModelNotDownloaded as exc:
            raise SearchError(str(exc)) from exc
    return search_vectors(loaded, embedder.encode([query])[0], k)


def format_hits(hits: list[Hit]) -> str:
    if not hits:
        return "No results."
    rows = []
    for rank, hit in enumerate(hits, start=1):
        c = hit.chunk
        rows.append(
            f"{rank}. {c.path}:{c.start_line}-{c.end_line}  {c.kind:<10}  {c.name}  "
            f"score={hit.score:.3f}"
        )
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--query", help="code or text to search for")
    source.add_argument("--query-file", type=Path, help="file whose contents are the query")
    parser.add_argument("-k", type=int, default=5, help="number of results (default 5)")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    query = args.query if args.query is not None else args.query_file.read_text(encoding="utf-8")
    if not query.strip():
        print("The query is empty.", file=sys.stderr)
        return 2
    try:
        hits = search_repo(args.repo, query, args.k)
    except SearchError as exc:
        print(f"Search failed: {exc}", file=sys.stderr)
        return 1
    print(format_hits(hits))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
