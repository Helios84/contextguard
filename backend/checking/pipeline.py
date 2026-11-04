"""One check, as fixed steps in a fixed order:

1. input check (size and encoding; nothing is spent on bad input)
2. confirm the clone is at the pinned commit
3. evidence: reference examples from rules.json, then retrieved chunks
4. prompt
5. one model call
6. validation ("evidence or silence")
7. one log line in data/logs/checks.jsonl

There are no loops, no tools and no retries.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR, Repository
from backend.checking.model import Client, ModelCallError, Settings, call_model, redact
from backend.checking.prompt import Prompt, build_prompt
from backend.checking.schemas import CheckResult
from backend.checking.validation import validate_findings
from backend.indexing.search import SearchError
from backend.retrieval.evidence import EvidenceError, Retriever, build_evidence
from backend.validate_config import read_git_head

MAX_SNIPPET_BYTES = 20_000
MAX_SNIPPET_LINES = 400
MAX_PROMPT_CHARS = 200_000
CHECK_LOG = DATA_DIR / "logs" / "checks.jsonl"

HeadReader = Callable[[Path], str | None]


class CheckError(RuntimeError):
    """A check that could not run; the message is one safe line."""


def prepare_snippet(data: bytes | str) -> list[str]:
    """Snippet lines, or CheckError if it is empty, not UTF-8 text, or too large."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > MAX_SNIPPET_BYTES:
        raise CheckError(
            f"The snippet is {len(raw):,} bytes; the limit is {MAX_SNIPPET_BYTES:,} bytes."
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CheckError(f"The snippet is not valid UTF-8 text (byte {exc.start}).") from None
    if "\x00" in text:
        raise CheckError("The snippet is not text (it contains NUL bytes).")
    text = text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    if not text.strip():
        raise CheckError("The snippet is empty.")
    lines = text.split("\n")
    if len(lines) > MAX_SNIPPET_LINES:
        raise CheckError(
            f"The snippet has {len(lines)} lines; the limit is {MAX_SNIPPET_LINES} lines."
        )
    return lines


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
) -> dict[str, Any]:
    """Hashes and ids only: never the snippet text, never the key."""
    entry: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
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
    return entry


def run_check(
    repo: Repository,
    snippet: bytes | str,
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever | None,
    head_reader: HeadReader = read_git_head,
    log_path: Path | None = CHECK_LOG,
) -> CheckResult:
    """Check one snippet. retriever=None means retrieval is off."""
    # 1. Input.
    snippet_lines = prepare_snippet(snippet)
    retrieval = retriever is not None

    # 2. Clone at the pinned commit, so reference line numbers are right.
    pinned = repo.config.pinned_commit
    head = head_reader(repo.clone_path)
    if head != pinned:
        found = "could not be read" if head is None else f"is at {head[:12]}"
        raise CheckError(
            f"The clone at {repo.clone_path} {found}; it must be at the pinned commit {pinned[:12]}."
        )

    # 3. Evidence.
    try:
        evidence = build_evidence(repo, "\n".join(snippet_lines), retriever)
    except (EvidenceError, SearchError) as exc:
        raise CheckError(str(exc)) from None

    # 4. Prompt.
    rules = repo.rules.rules
    prompt = build_prompt(repo.config.label, rules, snippet_lines, evidence)
    size = len(prompt.system) + len(prompt.user)
    if size > MAX_PROMPT_CHARS:
        raise CheckError(f"The prompt is {size:,} characters; the limit is {MAX_PROMPT_CHARS:,}.")

    # 5. Model call.
    try:
        answer = call_model(client, settings, prompt)
    except ModelCallError as exc:
        message = redact(str(exc), settings)
        if log_path is not None:
            write_log(
                log_path,
                _log_entry(repo, settings, retrieval, snippet_lines, prompt, None, message, evidence),
            )
        raise CheckError(message) from None

    # 6. Validation.
    validated = validate_findings(answer.findings, rules, snippet_lines, evidence)
    result = CheckResult(
        repo=repo.config.name,
        repo_label=repo.config.label,
        pinned_commit=pinned,
        model=settings.model,
        retrieval=retrieval,
        rules_checked=len(rules),
        rule_ids=[r.id for r in rules],
        snippet_lines=len(snippet_lines),
        findings=validated.findings,
        dropped=validated.dropped,
        evidence=evidence,
        prompt_sha256=prompt.sha256,
        latency_ms=answer.latency_ms,
        usage=answer.usage,
    )

    # 7. Log.
    if log_path is not None:
        write_log(
            log_path,
            _log_entry(repo, settings, retrieval, snippet_lines, prompt, result, None, evidence),
        )
    return result
