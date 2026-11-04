"""Evidence or silence: keep a finding only if everything it cites is real.

A finding is dropped, with a recorded reason, when any check fails:
- it does not match the output schema
- its rule_id is not in rules.json
- its confidence is low
- its snippet lines are outside the snippet, or its quote is not in them
- it has no evidence, or an evidence item cites a block that was not in the
  prompt, lines outside that block, or a quote that is not in those lines
- it repeats an earlier finding (same rule, same lines)

Quotes are compared after collapsing all whitespace, so line breaks and
indentation differences do not matter; any other difference does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from backend.config import Rule
from backend.checking.schemas import (
    DroppedFinding,
    EvidenceBlock,
    ModelFinding,
    ReportedEvidence,
    ReportedFinding,
)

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


def _check(
    finding: ModelFinding,
    rules: dict[str, Rule],
    snippet_lines: list[str],
    blocks: dict[str, EvidenceBlock],
) -> ReportedFinding:
    rule = rules.get(finding.rule_id)
    if rule is None:
        raise _Drop(f"rule {finding.rule_id!r} is not in rules.json")
    if finding.confidence == "low":
        raise _Drop("confidence is low")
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
                fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
                raise _Drop(f"does not match the output schema ({', '.join(fields) or 'shape'})")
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
