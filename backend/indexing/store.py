"""Save and load an index: data/index/<repo>/{index.faiss, chunks.jsonl, meta.json}.

Row i of the FAISS index is line i of chunks.jsonl. Vectors have length 1, so
the inner product the index returns is the cosine similarity. meta.json is
written last; a folder without it is an unfinished build and is not loaded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import faiss
import numpy as np

from backend.config import INDEX_DIR
from backend.indexing.chunking import Chunk

INDEX_FILE = "index.faiss"
CHUNKS_FILE = "chunks.jsonl"
META_FILE = "meta.json"
FORMAT_VERSION = 1


class IndexNotFound(RuntimeError):
    pass


def index_dir(repo: str, base: Path = INDEX_DIR) -> Path:
    return base / repo


@dataclass
class LoadedIndex:
    index: Any  # faiss.Index
    chunks: list[Chunk]
    meta: dict[str, Any]


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


def write_index(
    directory: Path, vectors: np.ndarray, chunks: list[Chunk], meta: dict[str, Any]
) -> None:
    if len(vectors) != len(chunks):
        raise ValueError(f"{len(vectors)} vectors for {len(chunks)} chunks")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / META_FILE).unlink(missing_ok=True)

    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(np.ascontiguousarray(vectors, dtype=np.float32))
    faiss.write_index(index, str(directory / INDEX_FILE))

    with (directory / CHUNKS_FILE).open("w", encoding="utf-8", newline="\n") as f:
        for chunk in chunks:
            f.write(json.dumps(chunk.to_json(), ensure_ascii=False) + "\n")

    meta = {"format_version": FORMAT_VERSION, **meta}
    (directory / META_FILE).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def load_index(directory: Path) -> LoadedIndex:
    meta_path = directory / META_FILE
    if not meta_path.is_file():
        raise IndexNotFound(f"No finished index in {directory}. Build it first.")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("format_version") != FORMAT_VERSION:
        raise IndexNotFound(f"Index in {directory} has an old format. Rebuild it.")

    index = faiss.read_index(str(directory / INDEX_FILE))
    with (directory / CHUNKS_FILE).open(encoding="utf-8") as f:
        chunks = [Chunk.from_json(json.loads(line)) for line in f if line.strip()]
    if index.ntotal != len(chunks):
        raise IndexNotFound(f"Index in {directory} is inconsistent. Rebuild it.")
    return LoadedIndex(index, chunks, meta)


def search_vectors(loaded: LoadedIndex, query: np.ndarray, k: int) -> list[Hit]:
    """The k chunks closest to one query vector, best first."""
    k = min(k, len(loaded.chunks))
    if k <= 0:
        return []
    scores, rows = loaded.index.search(np.asarray(query, dtype=np.float32).reshape(1, -1), k)
    return [
        Hit(loaded.chunks[row], float(score))
        for score, row in zip(scores[0], rows[0], strict=True)
        if row >= 0
    ]
