"""Evidence or silence: keep a finding only if everything it cites is real.

A finding is dropped, with a recorded reason, when any check fails:
- it does not match the output schema
- its rule_id is not in rules.json
- its confidence is low
- its snippet lines are outside the snippet, or its quote is not in them
- it has no evidence, or an evidence item cites a block that was not in the
  prompt, lines outside that block, or a quote that is not in those lines
- it repeats an earlier finding (same rule, same lines)

A finding on a diff (validate_diff_findings) must also name a checked file of
the diff, cite lines shown for that file within one hunk, and sit on added
lines: its range must hold an added line and its quote must be found in the
added lines of that range. Otherwise it is dropped as "not on an added line".

Quotes are compared after collapsing all whitespace, so line breaks and
indentation differences do not matter; any other difference does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from backend.config import Rule
from backend.checking.schemas import (
    DroppedDiffFinding,
    DroppedFinding,
    EvidenceBlock,
    ModelDiffFinding,
    ModelFinding,
    ReportedDiffFinding,
    ReportedEvidence,
    ReportedFinding,
)

if TYPE_CHECKING:  # a runtime import would be circular (diff_parser imports pipeline)
    from backend.checking.diff_parser import DiffFile

NOT_ADDED = "not on an added line"

_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def quote_in_lines(quote: str, lines: list[str]) -> bool:
    needle = normalize(quote)
    return bool(needle) and needle in normalize("\n".join(lines))


@dataclass
class Validated:
    findings: list[ReportedFinding]
    dropped: list[DroppedFinding]


class _Drop(Exception):
    pass


def _check_evidence(finding: ModelFinding, blocks: dict[str, EvidenceBlock]) -> list[ReportedEvidence]:
    if not finding.evidence:
        raise _Drop("no evidence cited")
    reported = []
    for item in finding.evidence:
        block = blocks.get(item.evidence_id)
        if block is None:
            raise _Drop(f"evidence id {item.evidence_id!r} was not provided in the prompt")
        if not (block.start_line <= item.start_line <= item.end_line <= block.end_line):
            raise _Drop(
                f"evidence {item.evidence_id} lines {item.start_line}-{item.end_line} are "
                f"outside the block ({block.start_line}-{block.end_line})"
            )
        offset = block.start_line
        cited = block.lines[item.start_line - offset : item.end_line - offset + 1]
        if not quote_in_lines(item.quote, cited):
            raise _Drop(
                f"evidence {item.evidence_id} quote not found in lines "
                f"{item.start_line}-{item.end_line}"
            )
        reported.append(
            ReportedEvidence(
                evidence_id=block.evidence_id,
                source=block.source,
                path=block.path,
                start_line=item.start_line,
                end_line=item.end_line,
                quote=item.quote,
            )
        )
    return reported


def _check_rule(finding: ModelFinding, rules: dict[str, Rule]) -> Rule:
    rule = rules.get(finding.rule_id)
    if rule is None:
        raise _Drop(f"rule {finding.rule_id!r} is not in rules.json")
    if finding.confidence == "low":
        raise _Drop("confidence is low")
    return rule


def _schema_drop(exc: ValidationError) -> _Drop:
    fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
    return _Drop(f"does not match the output schema ({', '.join(fields) or 'shape'})")


def _check(
    finding: ModelFinding,
    rules: dict[str, Rule],
    snippet_lines: list[str],
    blocks: dict[str, EvidenceBlock],
) -> ReportedFinding:
    rule = _check_rule(finding, rules)
    start, end = finding.snippet_start_line, finding.snippet_end_line
    if not (1 <= start <= end <= len(snippet_lines)):
        raise _Drop(f"snippet lines {start}-{end} are outside the snippet (1-{len(snippet_lines)})")
    if not quote_in_lines(finding.snippet_quote, snippet_lines[start - 1 : end]):
        raise _Drop(f"snippet quote not found in lines {start}-{end}")
    evidence = _check_evidence(finding, blocks)
    return ReportedFinding(
        rule_id=rule.id,
        rule_name=rule.name,
        snippet_start_line=start,
        snippet_end_line=end,
        snippet_quote=finding.snippet_quote,
        explanation=finding.explanation.strip(),
        evidence=evidence,
        confidence=finding.confidence,
    )


def _location(raw: Any) -> tuple[str | None, int | None, int | None]:
    if not isinstance(raw, dict):
        return None, None, None

    def as_int(value: Any) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    rule_id = raw.get("rule_id")
    return (
        rule_id if isinstance(rule_id, str) else None,
        as_int(raw.get("snippet_start_line")),
        as_int(raw.get("snippet_end_line")),
    )


def validate_findings(
    raw_findings: list[Any],
    rules: list[Rule],
    snippet_lines: list[str],
    evidence: list[EvidenceBlock],
) -> Validated:
    by_id = {r.id: r for r in rules}
    blocks = {b.evidence_id: b for b in evidence}
    kept: list[ReportedFinding] = []
    dropped: list[DroppedFinding] = []
    seen: set[tuple[str, int, int]] = set()

    for raw in raw_findings:
        rule_id, start, end = _location(raw)
        try:
            try:
                finding = ModelFinding.model_validate(raw)
            except ValidationError as exc:
                raise _schema_drop(exc) from None
            result = _check(finding, by_id, snippet_lines, blocks)
            key = (result.rule_id, result.snippet_start_line, result.snippet_end_line)
            if key in seen:
                raise _Drop("duplicate of an earlier finding (same rule and lines)")
            seen.add(key)
            kept.append(result)
        except _Drop as drop:
            dropped.append(
                DroppedFinding(
                    rule_id=rule_id, snippet_start_line=start, snippet_end_line=end, reason=str(drop)
                )
            )
    return Validated(kept, dropped)


def _check_diff(
    finding: ModelDiffFinding,
    rules: dict[str, Rule],
    files: dict[str, DiffFile],
    blocks: dict[str, EvidenceBlock],
) -> ReportedDiffFinding:
    rule = _check_rule(finding, rules)
    file = files.get(finding.path)
    if file is None:
        raise _Drop(f"file {finding.path!r} is not a checked file of the diff")
    start, end = finding.snippet_start_line, finding.snippet_end_line
    hunk = next((h for h in file.hunks if h.start_line <= start <= h.end_line), None)
    if hunk is None or end < start or end > hunk.end_line:
        raise _Drop(f"lines {start}-{end} are not shown lines of one hunk of {file.path}")
    cited = [line for line in hunk.lines if start <= line.number <= end]
    if not quote_in_lines(finding.snippet_quote, [line.text for line in cited]):
        raise _Drop(f"snippet quote not found in lines {start}-{end}")
    added = [line.text for line in cited if line.added]
    if not added or not quote_in_lines(finding.snippet_quote, added):
        raise _Drop(NOT_ADDED)
    evidence = _check_evidence(finding, blocks)
    return ReportedDiffFinding(
        path=file.path,
        rule_id=rule.id,
        rule_name=rule.name,
        snippet_start_line=start,
        snippet_end_line=end,
        snippet_quote=finding.snippet_quote,
        explanation=finding.explanation.strip(),
        evidence=evidence,
        confidence=finding.confidence,
    )


@dataclass
class ValidatedDiff:
    findings: list[ReportedDiffFinding]
    dropped: list[DroppedDiffFinding]


def validate_diff_findings(
    raw_findings: list[Any],
    rules: list[Rule],
    files: list[DiffFile],
    evidence: list[EvidenceBlock],
) -> ValidatedDiff:
    """Like validate_findings, for a diff: line numbers are new-file line numbers."""
    by_id = {r.id: r for r in rules}
    by_path = {f.path: f for f in files}
    blocks = {b.evidence_id: b for b in evidence}
    kept: list[ReportedDiffFinding] = []
    dropped: list[DroppedDiffFinding] = []
    seen: set[tuple[str, str, int, int]] = set()

    for raw in raw_findings:
        rule_id, start, end = _location(raw)
        path = raw.get("path") if isinstance(raw, dict) else None
        try:
            try:
                finding = ModelDiffFinding.model_validate(raw)
            except ValidationError as exc:
                raise _schema_drop(exc) from None
            result = _check_diff(finding, by_id, by_path, blocks)
            key = (result.path, result.rule_id, result.snippet_start_line, result.snippet_end_line)
            if key in seen:
                raise _Drop("duplicate of an earlier finding (same file, rule and lines)")
            seen.add(key)
            kept.append(result)
        except _Drop as drop:
            dropped.append(
                DroppedDiffFinding(
                    path=path if isinstance(path, str) else None,
                    rule_id=rule_id,
                    snippet_start_line=start,
                    snippet_end_line=end,
                    reason=str(drop),
                )
            )
    return ValidatedDiff(kept, dropped)
