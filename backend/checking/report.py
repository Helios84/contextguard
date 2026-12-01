"""Print a check result as text or as JSON.

The header always states how many rules were checked. A result with no
surviving finding says "No confident finding", never "No problems found".
"""

from __future__ import annotations

import json
from typing import Any

from backend.checking.schemas import CheckResult

NO_FINDING = "No confident finding."


def header(result: CheckResult) -> str:
    ids = ", ".join(result.rule_ids)
    return f"Checked against {result.rules_checked} project rules ({ids}) of {result.repo_label}"


def _indent(text: str, prefix: str) -> list[str]:
    return [prefix + line for line in text.split("\n")]


def format_text(result: CheckResult) -> str:
    out = [header(result), "Only these rules were checked; this is not a full code review.", ""]

    if not result.findings:
        out += [NO_FINDING, ""]
    for n, f in enumerate(result.findings, start=1):
        lines = (
            f"line {f.snippet_start_line}"
            if f.snippet_start_line == f.snippet_end_line
            else f"lines {f.snippet_start_line}-{f.snippet_end_line}"
        )
        out.append(f"{n}. {f.rule_id}  {f.rule_name}  (confidence: {f.confidence})")
        out.append(f"   Snippet {lines}:")
        out += _indent(f.snippet_quote, "     > ")
        out.append(f"   Why: {f.explanation}")
        out.append("   Evidence:")
        for e in f.evidence:
            kind = "reference example" if e.source == "reference" else "retrieved code"
            out.append(f"     {e.evidence_id}  {e.path}:{e.start_line}-{e.end_line}  ({kind})")
            out += _indent(e.quote, "       > ")
        out.append("")

    tokens = f"{result.usage.input_tokens:,} in / {result.usage.output_tokens:,} out"
    retrieved = result.retrieved
    retrieval = f"on, {len(retrieved)} chunks" if result.retrieval else "off"
    out += [
        "-" * 60,
        f"Model: {result.model}   Commit: {result.pinned_commit[:12]}   Retrieval: {retrieval}",
    ]
    for b in retrieved:
        out.append(
            f"  {b.evidence_id}  {b.path}:{b.start_line}-{b.end_line}  {b.kind} {b.name}"
            f"  score={b.score:.3f}"
        )
    if result.evidence_filtered:
        out.append(
            f"Left out of the evidence (they break a rule themselves): "
            f"{len(result.evidence_filtered)} chunks"
        )
    for c in result.evidence_filtered:
        out.append(
            f"  candidate {c.rank}  {c.path}:{c.start_line}-{c.end_line}  {c.kind} {c.name}  "
            f"matches {', '.join(c.rule_ids)}"
        )
    out.append(f"Dropped findings: {len(result.dropped)}")
    for d in result.dropped:
        where = (
            f"lines {d.snippet_start_line}-{d.snippet_end_line}"
            if d.snippet_start_line is not None
            else "no lines"
        )
        out.append(f"  - {d.rule_id or '?'} {where}: {d.reason}")
    t = result.timings_ms
    out.append(
        f"Total: {t.total / 1000:.1f} s   Model time: {result.latency_ms / 1000:.1f} s   "
        f"Tokens: {tokens}   Prompt SHA-256: {result.prompt_sha256[:16]}"
    )
    out.append(
        f"Steps (ms): input {t.input}, retrieval {t.retrieval} "
        f"({result.retrieval_candidates} candidates), filter {t.filter} "
        f"({len(result.evidence_filtered)} left out), references {t.references}, "
        f"prompt {t.prompt}, model {t.model}, validation {t.validation}"
    )
    return "\n".join(out)


def message(result: CheckResult) -> str:
    count = len(result.findings)
    if not count:
        return NO_FINDING
    return f"{count} finding{'s' if count > 1 else ''}."


def as_dict(result: CheckResult) -> dict[str, Any]:
    """The JSON shape shared by `--json` and the API."""
    return {"header": header(result), "message": message(result), **result.model_dump(mode="json")}


def format_json(result: CheckResult) -> str:
    return json.dumps(as_dict(result), indent=2, ensure_ascii=False)
