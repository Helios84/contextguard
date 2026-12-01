"""One check, as fixed steps in a fixed order:

1. input check (size and encoding; nothing is spent on bad input)
2. confirm the clone is at the pinned commit
3. evidence: reference examples from rules.json, then retrieved chunks;
   retrieved chunks matching a rule's violation signals are left out
4. prompt
5. one model call
6. validation ("evidence or silence")
7. one log line in data/logs/checks.jsonl

Each step is timed (timing.py); the times go into the result and the log
line. There are no loops, no tools and no retries.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR, Repository
from backend.checking.model import Client, ModelCallError, Settings, call_model, redact
from backend.checking.prompt import Prompt, build_prompt
from backend.checking.schemas import CheckResult, EvidenceBlock, FilteredChunk, Timings
from backend.checking.timing import StepTimer
from backend.checking.validation import validate_findings
from backend.indexing.search import SearchError
from backend.retrieval.evidence import EvidenceError, Retriever, build_evidence
from backend.retrieval.quality import QualityFilter
from backend.validate_config import read_git_head

MAX_SNIPPET_BYTES = 20_000
MAX_SNIPPET_LINES = 400
MAX_PROMPT_CHARS = 200_000
CHECK_LOG = DATA_DIR / "logs" / "checks.jsonl"

HeadReader = Callable[[Path], str | None]


# Control characters that never appear in source text (tab, newline, carriage
# return and form feed are allowed).
_CONTROL = re.compile(r"[\x01-\x08\x0b\x0e-\x1f\x7f]")


class CheckError(RuntimeError):
    """A check that could not run; the message is one safe line.

    `reason` names the kind of failure: "input" for a bad snippet, "too_large"
    for a snippet or prompt over a limit, "unavailable" when the clone or index
    is not ready, or the reason of a failed model call (see model.py).
    """

    def __init__(self, message: str, reason: str = "unavailable") -> None:
        super().__init__(message)
        self.reason = reason


def prepare_text(data: bytes | str, what: str = "snippet") -> list[str]:
    """Lines of pasted text, or CheckError if it is empty, not UTF-8 text, or too large.

    `what` names the input in messages ("snippet" or "diff"); both have the
    same limits.
    """
    try:
        raw = data.encode("utf-8") if isinstance(data, str) else data
    except UnicodeEncodeError:  # e.g. a lone surrogate from a JSON "\ud800" escape
        raise CheckError(f"The {what} is not valid UTF-8 text.", "input") from None
    if len(raw) > MAX_SNIPPET_BYTES:
        raise CheckError(
            f"The {what} is {len(raw):,} bytes; the limit is {MAX_SNIPPET_BYTES:,} bytes.",
            "too_large",
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CheckError(
            f"The {what} is not valid UTF-8 text (byte {exc.start}).", "input"
        ) from None
    if "\x00" in text:
        raise CheckError(f"The {what} is not text (it contains NUL bytes).", "input")
    if _CONTROL.search(text):
        raise CheckError(f"The {what} is not text (it contains control characters).", "input")
    text = text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    if not text.strip():
        raise CheckError(f"The {what} is empty.", "input")
    lines = text.split("\n")
    if len(lines) > MAX_SNIPPET_LINES:
        raise CheckError(
            f"The {what} has {len(lines)} lines; the limit is {MAX_SNIPPET_LINES} lines.",
            "too_large",
        )
    return lines


def prepare_snippet(data: bytes | str) -> list[str]:
    """Snippet lines, or CheckError if it is empty, not UTF-8 text, or too large."""
    return prepare_text(data, "snippet")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def filtered_log(filtered: list[FilteredChunk]) -> list[dict[str, Any]]:
    """Retrieved chunks left out of the evidence, for a log line: paths and rule ids only."""
    return [
        {"path": c.path, "lines": f"{c.start_line}-{c.end_line}", "rule_ids": c.rule_ids}
        for c in filtered
    ]


@dataclass(frozen=True)
class EvidenceSet:
    blocks: list[EvidenceBlock]
    filtered: list[FilteredChunk]  # retrieved candidates left out by the quality filter
    candidates: int  # hits the search returned before the filter (0 without retrieval)


def gather_evidence(
    repo: Repository, query: str, retriever: Retriever | None, timer: StepTimer | None = None
) -> EvidenceSet:
    """Evidence blocks with every retrieved chunk that matches a rule's violation
    signals left out, the chunks left out, and how many candidates the search
    returned. Raises EvidenceError or SearchError."""
    if retriever is None:
        return EvidenceSet(build_evidence(repo, query, None, timer=timer), [], 0)
    quality = QualityFilter.for_rules(retriever, repo.rules.rules, timer=timer)
    blocks = build_evidence(repo, query, quality, timer=timer)
    return EvidenceSet(blocks, quality.left_out, quality.candidates_seen)


def build_filtered_evidence(
    repo: Repository, query: str, retriever: Retriever | None
) -> tuple[list[EvidenceBlock], list[FilteredChunk]]:
    """gather_evidence without the counts: the blocks and the chunks left out."""
    found = gather_evidence(repo, query, retriever)
    return found.blocks, found.filtered


def write_log(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _log_entry(
    repo: Repository,
    settings: Settings,
    retrieval: bool,
    snippet_lines: list[str],
    prompt: Prompt,
    result: CheckResult | None,
    error: str | None,
    evidence: list[Any],
    filtered: list[FilteredChunk],
    check_id: str | None = None,
    candidates: int = 0,
    timings: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Hashes, ids, counts and times only: never the snippet text, never the key."""
    entry: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if check_id:
        entry["check_id"] = check_id
    entry |= {
        "repo": repo.config.name,
        "commit": repo.config.pinned_commit,
        "model": settings.model,
        "prompt_sha256": prompt.sha256,
        "snippet_sha256": _sha256("\n".join(snippet_lines)),
        "snippet_lines": len(snippet_lines),
        "retrieval": retrieval,
        "evidence": [
            {"id": b.evidence_id, "source": b.source, "path": b.path,
             "lines": f"{b.start_line}-{b.end_line}"}
            for b in evidence
        ],
        "evidence_filtered": filtered_log(filtered),
        "retrieval_candidates": candidates,
        "filtered_count": len(filtered),
        "status": "error" if error else "ok",
    }
    if error:
        entry["error"] = error
    if result is not None:
        entry["findings"] = [
            {"rule_id": f.rule_id, "lines": f"{f.snippet_start_line}-{f.snippet_end_line}",
             "confidence": f.confidence, "evidence": [e.evidence_id for e in f.evidence]}
            for f in result.findings
        ]
        entry["dropped"] = [d.model_dump() for d in result.dropped]
        entry["latency_ms"] = result.latency_ms
        entry["input_tokens"] = result.usage.input_tokens
        entry["output_tokens"] = result.usage.output_tokens
    if timings is not None:
        entry["timings_ms"] = timings
    return entry


def require_pinned_commit(repo: Repository, head_reader: HeadReader) -> None:
    """CheckError unless the clone is at the pinned commit."""
    pinned = repo.config.pinned_commit
    head = head_reader(repo.clone_path)
    if head != pinned:
        found = "could not be read" if head is None else f"is at {head[:12]}"
        raise CheckError(
            f"The clone at {repo.clone_path} {found}; it must be at the pinned commit {pinned[:12]}."
        )


def run_check(
    repo: Repository,
    snippet: bytes | str,
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever | None,
    head_reader: HeadReader = read_git_head,
    log_path: Path | None = CHECK_LOG,
    check_id: str | None = None,
) -> CheckResult:
    """Check one snippet. retriever=None means retrieval is off.

    check_id, when given, goes into the log line so that later records (such
    as a reviewer's decision on a finding) can refer to this check.
    """
    timer = StepTimer()
    retrieval = retriever is not None

    with timer.step("input"):
        # 1. Input.
        snippet_lines = prepare_snippet(snippet)
        # 2. Clone at the pinned commit, so reference line numbers are right.
        require_pinned_commit(repo, head_reader)
    pinned = repo.config.pinned_commit

    # 3. Evidence (timed as retrieval, filter and references).
    try:
        found = gather_evidence(repo, "\n".join(snippet_lines), retriever, timer)
    except (EvidenceError, SearchError) as exc:
        raise CheckError(str(exc)) from None
    evidence, filtered = found.blocks, found.filtered

    # 4. Prompt.
    rules = repo.rules.rules
    with timer.step("prompt"):
        prompt = build_prompt(repo.config.label, rules, snippet_lines, evidence)
        size = len(prompt.system) + len(prompt.user)
    if size > MAX_PROMPT_CHARS:
        raise CheckError(
            f"The prompt is {size:,} characters; the limit is {MAX_PROMPT_CHARS:,}.", "too_large"
        )

    def log(result: CheckResult | None, error: str | None) -> None:
        if log_path is not None:
            entry = _log_entry(
                repo, settings, retrieval, snippet_lines, prompt, result, error, evidence,
                filtered, check_id, found.candidates,
                result.timings_ms.model_dump() if result is not None else timer.as_dict(),
            )
            write_log(log_path, entry)

    # 5. Model call.
    try:
        with timer.step("model"):
            answer = call_model(client, settings, prompt)
    except ModelCallError as exc:
        message = redact(str(exc), settings)
        log(None, message)
        raise CheckError(message, exc.reason) from None

    # 6. Validation.
    with timer.step("validation"):
        validated = validate_findings(answer.findings, rules, snippet_lines, evidence)
    result = CheckResult(
        repo=repo.config.name,
        repo_label=repo.config.label,
        repo_url=repo.config.url,
        pinned_commit=pinned,
        model=settings.model,
        retrieval=retrieval,
        rules_checked=len(rules),
        rule_ids=[r.id for r in rules],
        snippet_lines=len(snippet_lines),
        findings=validated.findings,
        dropped=validated.dropped,
        evidence=evidence,
        evidence_filtered=filtered,
        retrieval_candidates=found.candidates,
        prompt_sha256=prompt.sha256,
        latency_ms=answer.latency_ms,
        usage=answer.usage,
        timings_ms=Timings(**timer.as_dict()),
    )

    # 7. Log.
    log(result, None)
    return result
