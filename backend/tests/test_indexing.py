"""Tests for backend.indexing.

Every test builds a tiny fictional repository in a temporary folder and uses
a fake embedder, so no model is downloaded and the real target clone is never
touched.
"""

from __future__ import annotations

import json
import os
import re
import zlib
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from backend.indexing.build import BuildError, build_index
from backend.indexing.chunking import ChunkingError, chunk_source, embedding_text
from backend.indexing.files import glob_to_regex, is_secret_file, resolve_scope, walk_sources
from backend.indexing.search import SearchError, search_repo
from backend.indexing.store import CHUNKS_FILE, INDEX_FILE, META_FILE

COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
EXCLUDE = ["**/tests/**", "**/test_*.py", "**/migrations/**"]

SERVICE = "\n".join(
    [
        '"""Billing service for a fictional shop."""',  # 1
        "",
        "import os",
        "from typing import Any",
        "",
        "LIMIT = 10",  # 6
        "",
        "",
        "def top_level(x: int) -> int:",  # 9
        "    return x + LIMIT",
        "",
        "",
        "@register",  # 13
        "class InvoiceService:",
        '    """Invoices."""',
        "",
        "    rate = 2",  # 17
        "",
        "    @staticmethod",  # 19
        "    def compute(amount: int) -> int:",
        "        return amount * 2",
        "",
        "    async def fetch(self) -> Any:",  # 23
        "        return None",
        "",
        "",
        "# wiring",  # 27
        "router = object()",
        "",
    ]
)

REPOSITORY = "\n".join(
    [
        "from demo_orm import select",
        "",
        "",
        "class InvoiceRepository:",
        "    def get_by_customer(self, session, customer_id):",
        "        statement = select(Invoice).where(Invoice.customer_id == customer_id)",
        "        return session.execute(statement)",
        "",
    ]
)


class FakeEmbedder:
    """Bag-of-words vectors: texts sharing more words get closer vectors."""

    model_name = "fake-embedder"
    max_seq_length = 64
    dimension = 256

    def __init__(self) -> None:
        self.calls = 0

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return re.findall(r"[a-z_]+", text.lower())

    def encode(self, texts: Sequence[str], show_progress: bool = False) -> np.ndarray:
        self.calls += 1
        out = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in self._tokens(text):
                out[row, zlib.crc32(token.encode()) % self.dimension] += 1
            norm = np.linalg.norm(out[row])
            if norm:
                out[row] /= norm
        return out

    def count_tokens(self, texts: Sequence[str]) -> list[int]:
        return [len(self._tokens(t)) for t in texts]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A fictional repository with code in scope, excluded files and secret files."""
    root = tmp_path / "clone"
    app = root / "src" / "app"
    write(app / "__init__.py", "")
    write(app / "billing" / "__init__.py", "")
    write(app / "billing" / "service.py", SERVICE)
    write(app / "billing" / "repository.py", REPOSITORY)
    write(app / "billing" / "broken.py", "def broken(:\n    pass\n")
    # Excluded by config.
    write(app / "tests" / "test_service.py", "def test_x():\n    assert True\n")
    write(app / "billing" / "test_helpers.py", "def helper():\n    pass\n")
    write(app / "migrations" / "0001_init.py", "def upgrade():\n    pass\n")
    # Secret-looking files: never opened, even when named *.py.
    write(app / ".env", "PLACEHOLDER=1\n")
    write(app / ".env.local.py", "this is ( not python\n")
    write(app / "server.key", "placeholder\n")
    write(app / "server.pem", "placeholder\n")
    # Skipped folders, other file types, and code outside the scope.
    write(app / "node_modules" / "pkg" / "index.py", "x = 1\n")
    write(app / ".git" / "hooks" / "hook.py", "x = 1\n")
    write(app / "__pycache__" / "cached.py", "x = 1\n")
    write(app / "notes.md", "# notes\n")
    write(root / "other" / "outside.py", "x = 1\n")
    return root


@pytest.fixture
def repos_dir(tmp_path: Path, clone: Path) -> Path:
    folder = tmp_path / "repos" / "demo"
    config = {
        "name": "demo",
        "label": "example/demo — main",
        "path": str(clone),
        "pinned_commit": COMMIT,
        "include": ["src/app/"],
        "exclude": EXCLUDE,
        "embedding": {"model": "fake-embedder", "revision": "c" * 40, "max_seq_length": 64},
    }
    write(folder / "config.json", json.dumps(config))
    return folder.parent


def at_pinned(_clone: Path) -> str:
    return COMMIT


def build(repos_dir: Path, tmp_path: Path, embedder: FakeEmbedder | None = None) -> dict:
    return build_index(
        "demo",
        repos_dir=repos_dir,
        out_base=tmp_path / "index",
        environ={},
        embedder=embedder or FakeEmbedder(),
        head_reader=at_pinned,
        log=lambda _msg: None,
    )


# --- chunking -------------------------------------------------------------


def test_chunks_functions_methods_and_gaps() -> None:
    chunks = chunk_source(SERVICE, "demo", "src/app/billing/service.py")
    assert [(c.kind, c.name, c.start_line, c.end_line) for c in chunks] == [
        ("module_gap", "<module>", 1, 6),
        ("function", "top_level", 9, 10),
        ("class_gap", "InvoiceService", 13, 17),
        ("method", "InvoiceService.compute", 19, 21),
        ("method", "InvoiceService.fetch", 23, 24),
        ("module_gap", "<module>", 27, 28),
    ]


def test_chunk_text_matches_its_lines() -> None:
    lines = SERVICE.split("\n")
    for chunk in chunk_source(SERVICE, "demo", "service.py"):
        assert chunk.text == "\n".join(lines[chunk.start_line - 1 : chunk.end_line])
        assert chunk.repo == "demo" and chunk.path == "service.py"


def test_import_block_is_a_gap_chunk() -> None:
    first = chunk_source(SERVICE, "demo", "service.py")[0]
    assert first.kind == "module_gap"
    assert "import os\nfrom typing import Any" in first.text


def test_decorators_belong_to_their_definition() -> None:
    chunks = {c.name: c for c in chunk_source(SERVICE, "demo", "service.py")}
    assert chunks["InvoiceService.compute"].text.lstrip().startswith("@staticmethod")
    assert chunks["InvoiceService"].text.startswith("@register")


def test_comment_only_gaps_are_dropped() -> None:
    source = "# header comment\n\n\ndef only():\n    return 1\n\n# footer\n"
    assert [c.kind for c in chunk_source(source, "demo", "m.py")] == ["function"]


def test_crlf_line_endings_keep_line_numbers(tmp_path: Path) -> None:
    from backend.indexing.chunking import chunk_file

    path = tmp_path / "crlf.py"
    path.write_bytes(SERVICE.replace("\n", "\r\n").encode("utf-8"))
    by_crlf = chunk_file(path, "demo", "crlf.py")
    assert by_crlf == chunk_source(SERVICE, "demo", "crlf.py")


def test_syntax_error_raises_chunking_error() -> None:
    with pytest.raises(ChunkingError, match="syntax error at line 1"):
        chunk_source("def broken(:\n    pass\n", "demo", "broken.py")


def test_embedding_text_has_location_header() -> None:
    chunk = chunk_source(SERVICE, "demo", "src/service.py")[1]
    assert embedding_text(chunk).startswith("# src/service.py :: top_level\ndef top_level")


# --- file walk ------------------------------------------------------------


def test_walk_finds_only_python_files_in_scope(clone: Path) -> None:
    walk = walk_sources(clone, ["src/app/"], EXCLUDE)
    assert [f.rel_path for f in walk.files] == [
        "src/app/__init__.py",
        "src/app/billing/__init__.py",
        "src/app/billing/broken.py",
        "src/app/billing/repository.py",
        "src/app/billing/service.py",
    ]
    assert walk.excluded["config_exclude"] == 3
    assert walk.excluded["secret"] == 4


@pytest.mark.parametrize(
    "name", [".env", ".env.local", ".env.local.py", ".ENV", "server.key", "cert.PEM"]
)
def test_secret_names(name: str) -> None:
    assert is_secret_file(name)


@pytest.mark.parametrize("name", ["service.py", "environment.py", "keys.py", "env.py"])
def test_ordinary_names(name: str) -> None:
    assert not is_secret_file(name)


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/tests/**", "src/app/tests/test_a.py", True),
        ("**/tests/**", "tests/a.py", True),
        ("**/tests/**", "src/app/contests/a.py", False),
        ("**/test_*.py", "src/app/test_a.py", True),
        ("**/test_*.py", "src/test_dir/a.py", False),
        ("**/conftest.py", "conftest.py", True),
        ("**/*_pb2.py", "src/api/user_pb2.py", True),
    ],
)
def test_exclude_globs(pattern: str, path: str, expected: bool) -> None:
    assert bool(glob_to_regex(pattern).fullmatch(path)) is expected


@pytest.mark.parametrize("include", ["../other", "/etc", "C:/Windows", "src/../../x"])
def test_include_outside_the_clone_is_rejected(clone: Path, include: str) -> None:
    with pytest.raises(ValueError):
        resolve_scope(clone.resolve(), include)


def test_missing_include_folder_is_rejected(clone: Path) -> None:
    with pytest.raises(ValueError, match="not a folder"):
        resolve_scope(clone.resolve(), "src/missing/")


def test_symlinks_are_not_followed(clone: Path) -> None:
    outside = clone / "other"
    app = clone / "src" / "app"
    try:
        os.symlink(outside, app / "linked_dir", target_is_directory=True)
        os.symlink(outside / "outside.py", app / "linked_file.py")
    except (OSError, NotImplementedError):
        pytest.skip("creating symbolic links is not allowed here")
    walk = walk_sources(clone, ["src/app/"], EXCLUDE)
    paths = [f.rel_path for f in walk.files]
    assert not any("linked" in p or "outside" in p for p in paths)
    assert walk.excluded["link"] == 2


@pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")
def test_windows_junctions_are_not_followed(clone: Path) -> None:
    import _winapi

    _winapi.CreateJunction(str(clone / "other"), str(clone / "src" / "app" / "junction_dir"))
    walk = walk_sources(clone, ["src/app/"], EXCLUDE)
    assert not any("junction" in f.rel_path or "outside" in f.rel_path for f in walk.files)
    assert walk.excluded["link"] == 1


# --- build and search -----------------------------------------------------


def test_build_writes_index_files_and_meta(repos_dir: Path, tmp_path: Path) -> None:
    meta = build(repos_dir, tmp_path)
    out = tmp_path / "index" / "demo"
    assert {p.name for p in out.iterdir()} == {INDEX_FILE, CHUNKS_FILE, META_FILE}

    saved = json.loads((out / META_FILE).read_text(encoding="utf-8"))
    assert saved.pop("format_version") == 1
    assert saved == meta
    assert meta["repo"] == "demo" and meta["pinned_commit"] == COMMIT
    assert meta["embedding"]["model"] == "fake-embedder"
    assert meta["file_count"] == 4  # five files found, broken.py skipped
    assert meta["files_without_chunks"] == 2  # the two empty __init__.py files
    assert meta["files_skipped"] == [
        {"path": "src/app/billing/broken.py", "reason": "syntax error at line 1"}
    ]
    assert meta["chunks_by_kind"] == {
        "class_gap": 2,
        "function": 1,
        "method": 3,
        "module_gap": 3,
    }
    assert meta["chunk_count"] == 9
    lines = (out / CHUNKS_FILE).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 9
    assert {json.loads(line)["path"] for line in lines} == {
        "src/app/billing/repository.py",
        "src/app/billing/service.py",
    }


def test_build_stops_when_clone_is_not_at_pinned_commit(repos_dir: Path, tmp_path: Path) -> None:
    embedder = FakeEmbedder()
    with pytest.raises(BuildError, match="pins"):
        build_index(
            "demo",
            repos_dir=repos_dir,
            out_base=tmp_path / "index",
            environ={},
            embedder=embedder,
            head_reader=lambda _clone: OTHER_COMMIT,
            log=lambda _msg: None,
        )
    assert embedder.calls == 0
    assert not (tmp_path / "index").exists()


def test_search_returns_the_query_chunk(repos_dir: Path, tmp_path: Path) -> None:
    build(repos_dir, tmp_path)
    query = "stmt = select(Invoice).where(Invoice.customer_id == customer_id)"
    hits = search_repo(
        "demo", query, k=3, repos_dir=repos_dir, index_base=tmp_path / "index",
        embedder=FakeEmbedder(),
    )
    assert len(hits) == 3
    top = hits[0].chunk
    assert (top.path, top.name, top.kind) == (
        "src/app/billing/repository.py",
        "InvoiceRepository.get_by_customer",
        "method",
    )
    assert hits[0].score >= hits[1].score >= hits[2].score


def test_search_finds_the_import_block(repos_dir: Path, tmp_path: Path) -> None:
    build(repos_dir, tmp_path)
    hits = search_repo(
        "demo", "import os\nfrom typing import Any", k=1, repos_dir=repos_dir,
        index_base=tmp_path / "index", embedder=FakeEmbedder(),
    )
    assert (hits[0].chunk.path, hits[0].chunk.kind, hits[0].chunk.start_line) == (
        "src/app/billing/service.py",
        "module_gap",
        1,
    )


def test_search_without_index_fails_clearly(repos_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(SearchError, match="Build it first"):
        search_repo(
            "demo", "anything", repos_dir=repos_dir, index_base=tmp_path / "index",
            embedder=FakeEmbedder(),
        )
