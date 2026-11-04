"""Split Python source into chunks with the built-in ast module.

The source is parsed, never imported or executed. Chunk kinds:

- function:   a top-level function, decorators included
- method:     a function directly inside a top-level class (name "Class.method")
- class_gap:  the rest of a class body: header, docstring, attributes, nested classes
- module_gap: module-level code between definitions: imports, constants, statements

Gap chunks matter for rules about module structure, such as imports at the
top of the module. Runs that hold only blank lines or comments are dropped.

The running Python must be at least as new as the target repository's
Python, or newer syntax in its files is reported as a syntax error.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

ChunkKind = Literal["function", "method", "class_gap", "module_gap"]
MODULE_NAME = "<module>"

_Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


@dataclass(frozen=True)
class Chunk:
    repo: str
    path: str  # relative to the repository root
    start_line: int  # 1-based, inclusive
    end_line: int  # inclusive
    kind: ChunkKind
    name: str
    text: str

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Chunk:
        return cls(**data)


class ChunkingError(Exception):
    """A file could not be read or parsed; the message says why."""


def embedding_text(chunk: Chunk) -> str:
    """Text given to the embedding model: a short location header, then the code."""
    return f"# {chunk.path} :: {chunk.name}\n{chunk.text}"


def read_source(path: Path) -> str:
    """File contents as text with "\\n" line endings, matching ast's line numbers."""
    try:
        with path.open(encoding="utf-8-sig", newline=None) as f:
            return f.read()
    except UnicodeDecodeError as exc:
        raise ChunkingError(f"not valid UTF-8 (byte {exc.start})") from exc
    except OSError as exc:
        raise ChunkingError(f"could not be read ({exc.strerror or type(exc).__name__})") from exc


def _span(node: _Definition) -> tuple[int, int]:
    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    return start, node.end_lineno or node.lineno


def _has_code(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def _gaps(
    lines: list[str], start: int, end: int, covered: list[tuple[int, int]]
) -> Iterator[tuple[int, int]]:
    """Line ranges inside [start, end] outside `covered`, trimmed of blank edges."""
    taken = {n for s, e in covered for n in range(s, e + 1)}
    run: list[int] = []
    for n in [*range(start, end + 1), None]:
        if n is not None and n not in taken:
            run.append(n)
            continue
        while run and not lines[run[0] - 1].strip():
            run.pop(0)
        while run and not lines[run[-1] - 1].strip():
            run.pop()
        if run and any(_has_code(lines[i - 1]) for i in run):
            yield run[0], run[-1]
        run = []


def chunk_source(source: str, repo: str, path: str) -> list[Chunk]:
    """All chunks of one file, sorted by start line."""
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise ChunkingError(f"syntax error at line {exc.lineno}") from exc
    except (ValueError, RecursionError) as exc:
        raise ChunkingError(f"could not be parsed ({type(exc).__name__})") from exc

    lines = source.split("\n")
    chunks: list[Chunk] = []

    def add(kind: ChunkKind, name: str, start: int, end: int) -> None:
        text = "\n".join(lines[start - 1 : end])
        chunks.append(Chunk(repo, path, start, end, kind, name, text))

    definitions: list[tuple[int, int]] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            start, end = _span(node)
            add("function", node.name, start, end)
            definitions.append((start, end))
        elif isinstance(node, ast.ClassDef):
            start, end = _span(node)
            definitions.append((start, end))
            methods: list[tuple[int, int]] = []
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                    m_start, m_end = _span(item)
                    add("method", f"{node.name}.{item.name}", m_start, m_end)
                    methods.append((m_start, m_end))
            for g_start, g_end in _gaps(lines, start, end, methods):
                add("class_gap", node.name, g_start, g_end)

    for g_start, g_end in _gaps(lines, 1, len(lines), definitions):
        add("module_gap", MODULE_NAME, g_start, g_end)

    chunks.sort(key=lambda c: (c.start_line, c.end_line))
    return chunks


def chunk_file(path: Path, repo: str, rel_path: str) -> list[Chunk]:
    return chunk_source(read_source(path), repo, rel_path)
