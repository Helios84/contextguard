"""Evidence quality: leave out retrieved code that breaks a rule itself.

The target repository has legacy code that breaks its own rules, and such
code must never be shown to the model as an example. Each rule in
rules.json may carry "violation_signals" (see ViolationSignals in
backend/config.py): conservative static signs that a chunk breaks it. A
retrieved chunk matching any rule's signals is left out of the evidence;
the index itself is not changed. To still show top-k chunks, QualityFilter
asks the search for more candidates and keeps the first k that pass.

Reference examples from rules.json are never filtered, but
check_references() reports any example whose code matches a signal, since
that would mean a signal is too broad.

Usage:
    python -m backend.retrieval.quality --repo <name>

Prints, for the whole index, how many chunks match each rule's signals with
a few example locations (paths and line numbers only, never code), then the
reference-example check. Runs fully offline; the clone is only read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from backend.checking.schemas import FilteredChunk, SignalHit
from backend.checking.timing import StepTimer
from backend.config import INDEX_DIR, Repository, Rule, list_repositories, load_repository
from backend.indexing.chunking import Chunk, ChunkingError, chunk_file
from backend.indexing.files import glob_to_regex, matches_any
from backend.indexing.store import CHUNKS_FILE, Hit, IndexNotFound, META_FILE, index_dir
from backend.retrieval.evidence import LINES_AFTER_EXAMPLE, LINES_BEFORE_EXAMPLE, Retriever

# Candidates asked for, so that k chunks remain after leaving some out.
CANDIDATES = 30
REPORT_EXAMPLES = 5


@dataclass(frozen=True)
class RuleSignals:
    """One rule's violation signals, compiled."""

    rule_id: str
    paths: tuple[re.Pattern[str], ...]  # empty: every path
    kinds: frozenset[str]  # empty: every kind
    patterns: tuple[re.Pattern[str], ...]

    def first_match(self, chunk: Chunk) -> int | None:
        """Repository line number of the first signal match in the chunk, or None."""
        if self.paths and not matches_any(chunk.path, self.paths):
            return None
        if self.kinds and chunk.kind not in self.kinds:
            return None
        offsets = [m.start() for p in self.patterns if (m := p.search(chunk.text))]
        if not offsets:
            return None
        return chunk.start_line + chunk.text.count("\n", 0, min(offsets))


def compile_signals(rules: Sequence[Rule]) -> list[RuleSignals]:
    """Compiled signals of every rule that has them, in rule order."""
    compiled = []
    for rule in rules:
        s = rule.violation_signals
        if s is None:
            continue
        compiled.append(
            RuleSignals(
                rule_id=rule.id,
                paths=tuple(glob_to_regex(p) for p in s.paths),
                kinds=frozenset(s.chunk_kinds),
                patterns=tuple(re.compile(p, re.MULTILINE) for p in s.patterns),
            )
        )
    return compiled


def signal_matches(chunk: Chunk, signals: Sequence[RuleSignals]) -> list[SignalHit]:
    """The rules whose signals the chunk matches; empty means it shows no known violation."""
    found = []
    for s in signals:
        line = s.first_match(chunk)
        if line is not None:
            found.append(SignalHit(rule_id=s.rule_id, line=line))
    return found


def filter_hits(
    hits: Sequence[Hit], signals: Sequence[RuleSignals], k: int
) -> tuple[list[Hit], list[FilteredChunk]]:
    """The first k hits that match no signal, and every candidate left out before them.

    Candidates after the k-th kept hit are not checked: they were never going
    to be shown, so they are not reported as left out.
    """
    kept: list[Hit] = []
    left_out: list[FilteredChunk] = []
    for rank, hit in enumerate(hits, start=1):
        if len(kept) == k:
            break
        found = signal_matches(hit.chunk, signals)
        if not found:
            kept.append(hit)
            continue
        c = hit.chunk
        left_out.append(FilteredChunk(
            path=c.path, start_line=c.start_line, end_line=c.end_line, name=c.name,
            kind=c.kind, rank=rank, score=round(hit.score, 4), matches=found,
        ))
    return kept, left_out


@dataclass
class QualityFilter:
    """A retriever that leaves out chunks matching any rule's violation signals.

    It asks the wrapped retriever for `candidates` hits (at least k) and
    returns the first k that pass. Everything left out is kept in `left_out`,
    in candidate order. Use one QualityFilter per check.
    """

    retriever: Retriever
    signals: list[RuleSignals]
    candidates: int = CANDIDATES
    left_out: list[FilteredChunk] = field(default_factory=list)
    timer: StepTimer | None = None  # times the "retrieval" and "filter" steps
    candidates_seen: int = 0  # hits the wrapped retriever returned

    @classmethod
    def for_rules(
        cls, retriever: Retriever, rules: Sequence[Rule], timer: StepTimer | None = None
    ) -> QualityFilter:
        return cls(retriever, compile_signals(rules), timer=timer)

    def __call__(self, query: str, k: int) -> list[Hit]:
        timer = self.timer or StepTimer()
        with timer.step("retrieval"):
            hits = self.retriever(query, max(k, self.candidates))
        self.candidates_seen += len(hits)
        with timer.step("filter"):
            kept, left_out = filter_hits(hits, self.signals, k)
        self.left_out.extend(left_out)
        return kept


# ---- reference examples ---------------------------------------------------------


@dataclass(frozen=True)
class ReferenceProblem:
    """A chunk around a reference example that matches some rule's signals."""

    example_rule_id: str
    file: str
    line: int
    chunk_start: int
    chunk_end: int
    matches: list[SignalHit]

    def describe(self) -> str:
        hits = ", ".join(f"{m.rule_id} at line {m.line}" for m in self.matches)
        return (f"{self.example_rule_id} example {self.file}:{self.line} - chunk "
                f"{self.chunk_start}-{self.chunk_end} matches {hits}")


def check_references(repo: Repository) -> list[ReferenceProblem]:
    """Every chunk overlapping a reference example's shown window, checked against
    every rule's signals. Empty means all reference examples pass.

    Raises ChunkingError if an example file cannot be read or parsed.
    """
    signals = compile_signals(repo.rules.rules)
    if not signals:
        return []
    chunks_by_file: dict[str, list[Chunk]] = {}
    problems = []
    for rule in repo.rules.rules:
        for example in rule.examples:
            if example.file not in chunks_by_file:
                path = (repo.clone_path / example.file).resolve()
                if not path.is_relative_to(repo.clone_path.resolve()):
                    raise ChunkingError(f"{example.file} is outside the repository")
                chunks_by_file[example.file] = chunk_file(path, repo.config.name, example.file)
            start = example.line - LINES_BEFORE_EXAMPLE
            end = example.line + LINES_AFTER_EXAMPLE
            for chunk in chunks_by_file[example.file]:
                if chunk.start_line > end or chunk.end_line < start:
                    continue
                found = signal_matches(chunk, signals)
                if found:
                    problems.append(ReferenceProblem(
                        rule.id, example.file, example.line, chunk.start_line, chunk.end_line,
                        found,
                    ))
    return problems


# ---- whole-index report -----------------------------------------------------------


def read_chunks(repo: str, base: Path = INDEX_DIR) -> list[Chunk]:
    directory = index_dir(repo, base)
    if not (directory / META_FILE).is_file():
        raise IndexNotFound(f"No finished index in {directory}. Build it first.")
    with (directory / CHUNKS_FILE).open(encoding="utf-8") as f:
        return [Chunk.from_json(json.loads(line)) for line in f if line.strip()]


def index_report(chunks: Sequence[Chunk], rules: Sequence[Rule]) -> list[str]:
    signals = compile_signals(rules)
    by_rule: dict[str, list[tuple[Chunk, int]]] = {s.rule_id: [] for s in signals}
    flagged = 0
    for chunk in chunks:
        found = signal_matches(chunk, signals)
        flagged += bool(found)
        for m in found:
            by_rule[m.rule_id].append((chunk, m.line))

    total = len(chunks)

    def share(n: int) -> str:
        return f"{n:>5} of {total} chunks ({100 * n / total:.1f}%)" if total else f"{n:>5}"

    out = []
    names = {r.id: r.name for r in rules}
    for rule in rules:
        if rule.violation_signals is None:
            out.append(f"{rule.id}  {rule.name}: no violation signals")
            continue
        found = by_rule[rule.id]
        out.append(f"{rule.id}  {names[rule.id]}: {share(len(found))}")
        for chunk, line in found[:REPORT_EXAMPLES]:
            out.append(f"      {chunk.path}:{chunk.start_line}-{chunk.end_line}  "
                       f"{chunk.kind} {chunk.name}  first match at line {line}")
    out.append(f"Any rule: {share(flagged)}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    try:
        repo = load_repository(args.repo)
        chunks = read_chunks(args.repo)
    except (IndexNotFound, KeyError, OSError, ValueError) as exc:
        print(f"Report failed: {exc}", file=sys.stderr)
        return 1

    print(f"Violation signals over the index of {repo.config.label}")
    print("Chunks matching a rule's signals are never shown to the model as evidence.")
    print("")
    print("\n".join(index_report(chunks, repo.rules.rules)))
    print("")
    try:
        problems = check_references(repo)
    except ChunkingError as exc:
        print(f"Reference examples: could not be checked ({exc}).")
        return 1
    if not problems:
        print("Reference examples: all pass every rule's signals.")
        return 0
    print("Reference examples: some match a signal, so that signal is too broad:")
    print("\n".join(f"  {p.describe()}" for p in problems))
    return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
