"""Build the evidence blocks shown to the model.

Two kinds, numbered E1, E2, ... in this order:

- reference: a small window around every example line in rules.json, read
  from the clone. These are the authoritative "correct pattern" examples and
  are always included, with or without retrieval.
- retrieved: the top-k chunks from the code index that are closest to the
  whole snippet. They are extra context only: the target repository has
  legacy code that breaks its own rules, so retrieved code is not
  automatically correct.

The clone is only read, never modified or executed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from backend.config import Repository
from backend.indexing.chunking import ChunkingError, read_source
from backend.indexing.store import Hit
from backend.checking.schemas import EvidenceBlock
from backend.checking.timing import StepTimer

TOP_K = 5
LINES_BEFORE_EXAMPLE = 6
LINES_AFTER_EXAMPLE = 14
MAX_RETRIEVED_LINES = 80

Retriever = Callable[[str, int], list[Hit]]


class EvidenceError(RuntimeError):
    pass


@dataclass
class _Window:
    path: str
    start: int
    end: int
    rule_ids: list[str] = field(default_factory=list)


def _read_lines(clone: Path, relative: str) -> list[str]:
    rel = Path(relative)
    target = (clone / rel).resolve()
    if rel.is_absolute() or not target.is_relative_to(clone.resolve()):
        raise EvidenceError(f"Example path {relative!r} must be relative to the repository root.")
    if not target.is_file():
        raise EvidenceError(f"Example file {relative} was not found in the clone at {clone}.")
    try:
        return read_source(target).split("\n")
    except ChunkingError as exc:
        raise EvidenceError(f"Example file {relative} {exc}.") from exc


def _merge(windows: list[_Window]) -> list[_Window]:
    """Merge overlapping or touching windows in the same file, keeping first-seen order."""
    merged: list[_Window] = []
    for w in windows:
        for m in merged:
            if m.path == w.path and w.start <= m.end + 1 and m.start <= w.end + 1:
                m.start, m.end = min(m.start, w.start), max(m.end, w.end)
                m.rule_ids += [r for r in w.rule_ids if r not in m.rule_ids]
                break
        else:
            merged.append(_Window(w.path, w.start, w.end, list(w.rule_ids)))
    # A merge can make two earlier windows overlap; repeat until stable.
    return merged if len(merged) == len(windows) else _merge(merged)


def reference_blocks(repo: Repository) -> list[EvidenceBlock]:
    """One block per (merged) window around each rule's example lines."""
    files: dict[str, list[str]] = {}
    windows: list[_Window] = []
    for rule in repo.rules.rules:
        for example in rule.examples:
            if example.file not in files:
                files[example.file] = _read_lines(repo.clone_path, example.file)
            total = len(files[example.file])
            if example.line > total:
                raise EvidenceError(
                    f"{rule.id} example {example.file}:{example.line} is past the end "
                    f"of the file ({total} lines)."
                )
            start = max(1, example.line - LINES_BEFORE_EXAMPLE)
            end = min(total, example.line + LINES_AFTER_EXAMPLE)
            windows.append(_Window(example.file, start, end, [rule.id]))

    blocks = []
    for w in _merge(windows):
        lines = files[w.path][w.start - 1 : w.end]
        blocks.append(
            EvidenceBlock(
                evidence_id="",
                source="reference",
                path=w.path,
                start_line=w.start,
                end_line=w.end,
                lines=lines,
                rule_ids=w.rule_ids,
            )
        )
    return blocks


def retrieved_blocks(hits: list[Hit]) -> list[EvidenceBlock]:
    blocks = []
    for rank, hit in enumerate(hits, start=1):
        c = hit.chunk
        lines = c.text.split("\n")
        note = None
        if len(lines) > MAX_RETRIEVED_LINES:
            note = f"first {MAX_RETRIEVED_LINES} of {len(lines)} lines"
            lines = lines[:MAX_RETRIEVED_LINES]
        blocks.append(
            EvidenceBlock(
                evidence_id="",
                source="retrieved",
                path=c.path,
                start_line=c.start_line,
                end_line=c.start_line + len(lines) - 1,
                lines=lines,
                name=c.name,
                kind=c.kind,
                rank=rank,
                score=round(hit.score, 4),
                note=note,
            )
        )
    return blocks


def build_evidence(
    repo: Repository,
    snippet: str,
    retriever: Retriever | None,
    k: int = TOP_K,
    timer: StepTimer | None = None,
) -> list[EvidenceBlock]:
    """Reference blocks, then retrieved blocks (none when retriever is None), numbered.

    The search runs first and the reference examples are read second, the
    order the interface lists the steps in; the numbering is the same either
    way. With a timer, reading the references is its "references" step (a
    QualityFilter retriever times its own "retrieval" and "filter" steps).
    """
    retrieved = retrieved_blocks(retriever(snippet, k)) if retriever is not None else []
    timer = timer or StepTimer()
    with timer.step("references"):
        blocks = reference_blocks(repo)
    blocks += retrieved
    return [b.model_copy(update={"evidence_id": f"E{i}"}) for i, b in enumerate(blocks, start=1)]
