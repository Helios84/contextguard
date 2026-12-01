"""Check the added lines of a unified diff against a repository's rules.

The same fixed steps as a snippet check (pipeline.py), with one model call
for the whole diff:

1. input: the snippet size limits, then parsing (diff_parser.py); nothing is
   spent on bad input
2. confirm the clone is at the pinned commit
3. evidence: reference examples from rules.json, then chunks retrieved for
   the changed code (every file's shown lines, headed by its path as the
   path hint); retrieved chunks matching a rule's violation signals are
   left out
4. prompt: every changed Python file in ONE prompt, with clear file
   boundaries and new-file line numbers. If that is over the input limit,
   the check stops with "diff too large, check fewer files"
5. one model call
6. validation: "evidence or silence" as for a snippet, plus the finding must
   name a file of the diff and sit on added lines
7. one log line in data/logs/checks.jsonl (metadata only, never code)

There are no loops over the model, no tools and no retries.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import Repository
from backend.checking.diff_parser import DiffFile, ParsedDiff, parse_diff
from backend.checking.model import Client, ModelCallError, Settings, call_model, redact
from backend.checking.pipeline import (
    CHECK_LOG,
    MAX_PROMPT_CHARS,
    CheckError,
    HeadReader,
    filtered_log,
    gather_evidence,
    require_pinned_commit,
    write_log,
)
from backend.checking.prompt import Prompt, build_diff_prompt
from backend.checking.schemas import (
    DiffCheckResult,
    DiffFileOut,
    DiffHunkOut,
    DiffLineOut,
    EvidenceBlock,
    FilteredChunk,
    ModelDiffOutput,
    SkippedDiffFile,
    Timings,
)
from backend.checking.timing import StepTimer
from backend.checking.validation import validate_diff_findings
from backend.indexing.search import SearchError
from backend.retrieval.evidence import EvidenceError, Retriever
from backend.validate_config import read_git_head


def checkable(parsed: ParsedDiff) -> list[DiffFile]:
    """The files to check, or CheckError when the diff has none."""
    if parsed.files:
        return parsed.files
    count = len(parsed.skipped)
    raise CheckError(
        "The diff has no added lines in Python files, so there is nothing to check "
        f"({count} file{'s' if count != 1 else ''} skipped).",
        "input",
    )


def retrieval_query(files: list[DiffFile]) -> str:
    """Every file's shown lines, each file headed by a "# <path>" path hint."""
    parts = [
        "\n".join([f"# {f.path}", *(line.text for line in f.lines)]) for f in files
    ]
    return "\n\n".join(parts)


def _files_out(files: list[DiffFile]) -> list[DiffFileOut]:
    return [
        DiffFileOut(
            path=f.path,
            old_path=f.old_path,
            status=f.status,
            added_lines=f.added_count,
            hunks=[
                DiffHunkOut(
                    start_line=h.start_line,
                    end_line=h.end_line,
                    lines=[
                        DiffLineOut(number=line.number, text=line.text, added=line.added)
                        for line in h.lines
                    ],
                )
                for h in f.hunks
            ],
        )
        for f in files
    ]


def _log_entry(
    repo: Repository,
    settings: Settings,
    retrieval: bool,
    parsed: ParsedDiff,
    query: str,
    prompt: Prompt,
    evidence: list[EvidenceBlock],
    filtered: list[FilteredChunk],
    result: DiffCheckResult | None,
    error: str | None,
    check_id: str | None,
    candidates: int = 0,
    timings: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Paths, counts, hashes, ids and times only: never a line of code, never the key."""
    entry: dict[str, Any] = {"timestamp": datetime.now(UTC).isoformat(timespec="seconds")}
    if check_id:
        entry["check_id"] = check_id
    entry |= {
        "input": "diff",
        "repo": repo.config.name,
        "commit": repo.config.pinned_commit,
        "model": settings.model,
        "prompt_sha256": prompt.sha256,
        "snippet_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
        "snippet_lines": sum(len(f.lines) for f in parsed.files),
        "files": [
            {"path": f.path, "status": f.status, "added_lines": f.added_count,
             "shown_lines": len(f.lines)}
            for f in parsed.files
        ],
        "skipped": [{"path": s.path, "reason": s.reason} for s in parsed.skipped],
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
            {"path": f.path, "rule_id": f.rule_id,
             "lines": f"{f.snippet_start_line}-{f.snippet_end_line}",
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


def run_diff_check(
    repo: Repository,
    diff: bytes | str,
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever | None,
    head_reader: HeadReader = read_git_head,
    log_path: Path | None = CHECK_LOG,
    check_id: str | None = None,
    log_extra: Mapping[str, str | int] | None = None,
) -> DiffCheckResult:
    """Check the added lines of one diff. retriever=None means retrieval is off.
    log_extra adds metadata to the log line, e.g. the pull request number."""
    timer = StepTimer()
    retrieval = retriever is not None

    with timer.step("input"):
        # 1. Input.
        parsed = parse_diff(diff)
        files = checkable(parsed)
        # 2. Clone at the pinned commit.
        require_pinned_commit(repo, head_reader)

    # 3. Evidence: one retrieval for the whole diff.
    query = retrieval_query(files)
    try:
        found = gather_evidence(repo, query, retriever, timer)
    except (EvidenceError, SearchError) as exc:
        raise CheckError(str(exc)) from None
    evidence, filtered = found.blocks, found.filtered

    # 4. One prompt for every file.
    rules = repo.rules.rules
    with timer.step("prompt"):
        prompt = build_diff_prompt(repo.config.label, rules, files, evidence)
        size = len(prompt.system) + len(prompt.user)
    if size > MAX_PROMPT_CHARS:
        raise CheckError(
            f"The diff is too large to check in one call ({size:,} prompt characters; the "
            f"limit is {MAX_PROMPT_CHARS:,}). Check fewer files.",
            "too_large",
        )

    def log(result: DiffCheckResult | None, error: str | None) -> None:
        if log_path is not None:
            entry = _log_entry(
                repo, settings, retrieval, parsed, query, prompt, evidence, filtered, result,
                error, check_id, found.candidates,
                result.timings_ms.model_dump() if result is not None else timer.as_dict(),
            )
            if log_extra:
                entry |= dict(log_extra)
            write_log(log_path, entry)

    # 5. Model call.
    try:
        with timer.step("model"):
            answer = call_model(client, settings, prompt, ModelDiffOutput)
    except ModelCallError as exc:
        message = redact(str(exc), settings)
        log(None, message)
        raise CheckError(message, exc.reason) from None

    # 6. Validation.
    with timer.step("validation"):
        validated = validate_diff_findings(answer.findings, rules, files, evidence)
    result = DiffCheckResult(
        repo=repo.config.name,
        repo_label=repo.config.label,
        repo_url=repo.config.url,
        pinned_commit=repo.config.pinned_commit,
        model=settings.model,
        retrieval=retrieval,
        rules_checked=len(rules),
        rule_ids=[r.id for r in rules],
        snippet_lines=sum(len(f.lines) for f in files),
        findings=validated.findings,
        dropped=validated.dropped,
        evidence=evidence,
        evidence_filtered=filtered,
        retrieval_candidates=found.candidates,
        prompt_sha256=prompt.sha256,
        latency_ms=answer.latency_ms,
        usage=answer.usage,
        timings_ms=Timings(**timer.as_dict()),
        files=_files_out(files),
        skipped=[SkippedDiffFile(path=s.path, reason=s.reason) for s in parsed.skipped],
    )

    # 7. Log.
    log(result, None)
    return result
