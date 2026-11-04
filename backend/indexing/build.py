"""Build the code index for one repository.

Usage:
    python -m backend.indexing.build --repo <name>

Everything project-specific comes from repos/<name>/config.json. The clone
must be at the pinned commit; the only command run in it is
`git rev-parse HEAD`. Its files are read and parsed, never executed.
Output goes to data/index/<name>/.
"""

from __future__ import annotations

import argparse
import platform
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import INDEX_DIR, REPOS_DIR, RepoConfig, list_repositories, load_config
from backend.indexing.chunking import Chunk, ChunkingError, chunk_file, embedding_text
from backend.indexing.embedder import Embedder, ModelNotDownloaded, SentenceTransformerEmbedder
from backend.indexing.files import walk_sources
from backend.indexing.store import index_dir, write_index
from backend.validate_config import HeadReader, read_git_head

Log = Callable[[str], None]


class BuildError(RuntimeError):
    pass


def check_pinned_commit(config: RepoConfig, clone: Path, head_reader: HeadReader) -> None:
    if not clone.is_dir():
        raise BuildError(f"Clone not found at {clone}.")
    head = head_reader(clone)
    if head is None:
        raise BuildError(f"Could not read the commit of {clone} (git rev-parse HEAD).")
    if head != config.pinned_commit:
        raise BuildError(
            f"Clone at {clone} is at commit {head}, but config.json pins "
            f"{config.pinned_commit}. Check out the pinned commit, then build again."
        )


def build_index(
    name: str,
    repos_dir: Path = REPOS_DIR,
    out_base: Path = INDEX_DIR,
    environ: Mapping[str, str] | None = None,
    embedder: Embedder | None = None,
    head_reader: HeadReader = read_git_head,
    log: Log = print,
) -> dict[str, Any]:
    """Build data/index/<name>/ and return its meta.json contents."""
    started = time.perf_counter()
    config = load_config(name, repos_dir)
    if config.embedding is None:
        raise BuildError(f"repos/{name}/config.json has no 'embedding' section.")
    clone = config.clone_path(environ)
    check_pinned_commit(config, clone, head_reader)
    log(f"Clone {clone} is at the pinned commit {config.pinned_commit[:12]}.")

    try:
        walk = walk_sources(clone, config.include, config.exclude)
    except ValueError as exc:
        raise BuildError(str(exc)) from exc
    log(f"Found {len(walk.files)} source files in {', '.join(config.include)}.")
    walked = time.perf_counter()

    chunks: list[Chunk] = []
    skipped: list[dict[str, str]] = []
    files_without_chunks = 0
    for source in walk.files:
        try:
            file_chunks = chunk_file(source.path, name, source.rel_path)
        except ChunkingError as exc:
            skipped.append({"path": source.rel_path, "reason": str(exc)})
            continue
        files_without_chunks += not file_chunks
        chunks.extend(file_chunks)
    if not chunks:
        raise BuildError("No chunks were produced; nothing to index.")
    log(f"Split into {len(chunks)} chunks; {len(skipped)} files skipped.")
    chunked = time.perf_counter()

    if embedder is None:
        log(f"Loading embedding model {config.embedding.model} ...")
        try:
            embedder = SentenceTransformerEmbedder(config.embedding)
        except ModelNotDownloaded as exc:
            raise BuildError(str(exc)) from exc
    texts = [embedding_text(c) for c in chunks]
    truncated = sum(n > embedder.max_seq_length for n in embedder.count_tokens(texts))
    log(f"Embedding {len(texts)} chunks on CPU ({truncated} longer than "
        f"{embedder.max_seq_length} tokens are truncated) ...")
    vectors = embedder.encode(texts, show_progress=True)
    embedded = time.perf_counter()

    meta = {
        "repo": name,
        "label": config.label,
        "pinned_commit": config.pinned_commit,
        "include": config.include,
        "exclude": config.exclude,
        "embedding": {
            "model": embedder.model_name,
            "revision": config.embedding.revision,
            "max_seq_length": embedder.max_seq_length,
            "dimension": int(vectors.shape[1]),
            "similarity": "cosine",
        },
        "parser": f"Python {platform.python_version()} ast",
        "chunk_count": len(chunks),
        "chunks_by_kind": dict(sorted(Counter(c.kind for c in chunks).items())),
        "chunks_truncated": truncated,
        "file_count": len(walk.files) - len(skipped),
        "files_without_chunks": files_without_chunks,
        "files_skipped": skipped,
        "files_excluded": dict(sorted(walk.excluded.items())),
        "build_seconds": {
            "walk": round(walked - started, 2),
            "chunk": round(chunked - walked, 2),
            "embed": round(embedded - chunked, 2),
            "total": round(time.perf_counter() - started, 2),
        },
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    write_index(index_dir(name, out_base), vectors, chunks, meta)
    return meta


def format_summary(meta: dict[str, Any], directory: Path) -> str:
    kinds = ", ".join(f"{k} {n}" for k, n in meta["chunks_by_kind"].items())
    seconds = meta["build_seconds"]
    lines = [
        f"Index for {meta['repo']} written to {directory}",
        f"  commit   {meta['pinned_commit']}",
        f"  model    {meta['embedding']['model']} "
        f"(max {meta['embedding']['max_seq_length']} tokens)",
        f"  files    {meta['file_count']} indexed, {len(meta['files_skipped'])} skipped",
        f"  chunks   {meta['chunk_count']} ({kinds}); {meta['chunks_truncated']} truncated",
        f"  time     {seconds['total']} s (walk {seconds['walk']}, chunk {seconds['chunk']}, "
        f"embed {seconds['embed']})",
    ]
    lines += [f"  skipped  {s['path']}: {s['reason']}" for s in meta["files_skipped"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    try:
        meta = build_index(args.repo)
    except BuildError as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        return 1
    print(format_summary(meta, index_dir(args.repo)))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
