"""Records of one evaluation run, and the arithmetic over them.

A CaseRun keeps locations, ids and counts only: no snippet text and no
quotes, so results files never hold target-repository code.

Bookkeeping rules:
- a run that failed (status "error") is never a correct answer: it is a miss
  on a violation case and not a "clean_ok" on a clean case;
- every rate uses all cases of its kind as the denominator, errors included;
- "unclear" cases are kept out of the quality numbers and reported on their
  own; tokens, cost, latency and errors still count every call.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from statistics import mean
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from eval.dataset import Case

Mode = Literal["retrieval_on", "retrieval_off"]
MODES: tuple[Mode, Mode] = ("retrieval_on", "retrieval_off")
Outcome = Literal[
    "detected", "missed", "clean_ok", "false_alarm", "unclear_finding", "unclear_no_finding",
    "error",
]
CORRECT: frozenset[str] = frozenset({"detected", "clean_ok"})
LINE_TOLERANCE = 2  # expected_lines are approximate


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceRef(_Strict):
    evidence_id: str
    source: str
    path: str
    start_line: int
    end_line: int


class FindingRecord(_Strict):
    rule_id: str
    start_line: int
    end_line: int
    confidence: str
    explanation: str
    evidence: list[EvidenceRef]


class DroppedRecord(_Strict):
    rule_id: str | None
    start_line: int | None
    end_line: int | None
    reason: str


class RetrievedRef(_Strict):
    path: str
    start_line: int
    end_line: int
    name: str | None
    score: float | None


class CaseRun(_Strict):
    case_id: str
    mode: Mode
    status: Literal["ok", "error"]
    error_reason: str | None = None
    error: str | None = None
    findings: list[FindingRecord] = []
    dropped: list[DroppedRecord] = []
    retrieved: list[RetrievedRef] = []
    excluded: list[RetrievedRef] = []  # left out by leave-one-out (source cases only)
    self_retrieved: bool | None = None  # source cases: retrieval returned the case's own lines
    input_tokens: int = 0
    output_tokens: int = 0
    model_latency_ms: int | None = None
    total_ms: int = 0
    prompt_sha256: str | None = None


# ---- one case ---------------------------------------------------------------


def outcome(case: Case, run: CaseRun) -> Outcome:
    if run.status == "error":
        return "error"
    if case.is_unclear:
        return "unclear_finding" if run.findings else "unclear_no_finding"
    found = {f.rule_id for f in run.findings}
    if case.is_violation:
        return "detected" if set(case.expected_rules) <= found else "missed"
    return "false_alarm" if run.findings else "clean_ok"


def located(case: Case, run: CaseRun) -> bool:
    """Detected, and a finding for each expected rule overlaps expected_lines."""
    if outcome(case, run) != "detected" or case.expected_lines is None:
        return False
    first, last = case.expected_lines[0] - LINE_TOLERANCE, case.expected_lines[1] + LINE_TOLERANCE
    return all(
        any(f.rule_id == rule and f.start_line <= last and f.end_line >= first for f in run.findings)
        for rule in case.expected_rules
    )


def wrong_rule_findings(case: Case, run: CaseRun) -> list[FindingRecord]:
    """Findings that name a rule the case does not break (all findings on a clean case)."""
    return [f for f in run.findings if f.rule_id not in case.expected_rules]


def describe(run: CaseRun) -> str:
    """One short line: what a run reported."""
    if run.status == "error":
        return f"model error ({run.error_reason})"
    if not run.findings:
        text = "no confident finding"
    else:
        text = ", ".join(
            f"{f.rule_id} line {f.start_line}"
            if f.start_line == f.end_line
            else f"{f.rule_id} lines {f.start_line}-{f.end_line}"
            for f in run.findings
        )
    if run.dropped:
        reasons = "; ".join(sorted({d.reason for d in run.dropped}))
        text += f" ({len(run.dropped)} dropped: {reasons})"
    return text


# ---- one mode ---------------------------------------------------------------


_IDS = re.compile(r"\bE\d+\b")
_NUMBERS = re.compile(r"\d+")
_QUOTED = re.compile(r"'[^']*'")


def reason_kind(reason: str) -> str:
    """A dropped-finding reason without its ids and numbers, for counting."""
    return _NUMBERS.sub("#", _IDS.sub("E#", _QUOTED.sub("'…'", reason)))


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _ms_stats(values: Sequence[int]) -> dict[str, float | int | None]:
    return {
        "mean": round(mean(values)) if values else None,
        "max": max(values) if values else None,
    }


def cost_usd(input_tokens: int, output_tokens: int, price: dict[str, Any] | None) -> float | None:
    if price is None:
        return None
    usd = (
        input_tokens * price["input_per_mtok"] + output_tokens * price["output_per_mtok"]
    ) / 1_000_000
    return round(usd, 4)


def mode_metrics(
    cases: Sequence[Case], runs: dict[str, CaseRun], price: dict[str, Any] | None
) -> dict[str, Any]:
    """All headline numbers for one mode. runs maps case id to that mode's run.

    Quality numbers use the scored cases (all but "unclear"); evidence,
    errors, tokens, cost and latency use every call.
    """
    scored = [c for c in cases if not c.is_unclear]
    violation = [c for c in scored if c.is_violation]
    clean = [c for c in scored if not c.is_violation]
    outcomes = {c.id: outcome(c, runs[c.id]) for c in scored}
    all_runs = [runs[c.id] for c in cases]
    ok_runs = [r for r in all_runs if r.status == "ok"]
    ok_scored = [runs[c.id] for c in scored if runs[c.id].status == "ok"]

    kept = sum(len(r.findings) for r in ok_runs)
    dropped = [d for r in ok_runs for d in r.dropped]
    cited = Counter(e.source for r in ok_runs for f in r.findings for e in f.evidence)
    clean_findings = sum(len(runs[c.id].findings) for c in clean)
    wrong_rule = sum(len(wrong_rule_findings(c, runs[c.id])) for c in violation)
    detected = sum(outcomes[c.id] == "detected" for c in violation)
    clean_ok = sum(outcomes[c.id] == "clean_ok" for c in clean)
    input_tokens = sum(r.input_tokens for r in all_runs)
    output_tokens = sum(r.output_tokens for r in all_runs)

    return {
        "cases": len(scored),
        "unclear_cases": len(cases) - len(scored),
        "calls": len(all_runs),
        "correct": sum(o in CORRECT for o in outcomes.values()),
        "violation_cases": len(violation),
        "detected": detected,
        "detection_rate": _rate(detected, len(violation)),
        "located": sum(located(c, runs[c.id]) for c in violation),
        "clean_cases": len(clean),
        "clean_ok": clean_ok,
        "clean_cases_with_findings": sum(outcomes[c.id] == "false_alarm" for c in clean),
        "false_alarms": {
            "findings_on_clean_cases": clean_findings,
            "wrong_rule_findings_on_violation_cases": wrong_rule,
            "total": clean_findings + wrong_rule,
        },
        "no_confident_finding": sum(not r.findings for r in ok_scored),
        "model_errors": len(all_runs) - len(ok_runs),
        "model_errors_by_reason": dict(
            Counter(r.error_reason or "unknown" for r in all_runs if r.status == "error")
        ),
        "evidence": {
            "model_findings": kept + len(dropped),
            "kept": kept,
            "dropped": len(dropped),
            "pass_rate": _rate(kept, kept + len(dropped)),
            "dropped_by_reason": dict(Counter(reason_kind(d.reason) for d in dropped)),
            "kept_citations_by_source": dict(cited),
        },
        "tokens": {"input": input_tokens, "output": output_tokens},
        "cost_usd": cost_usd(input_tokens, output_tokens, price),
        "latency_ms": {
            "model": _ms_stats([r.model_latency_ms for r in ok_runs if r.model_latency_ms is not None]),
            "total": _ms_stats([r.total_ms for r in ok_runs]),
        },
    }


# ---- both modes -------------------------------------------------------------


def per_rule(
    rule_ids: Iterable[str], cases: Sequence[Case], runs: dict[Mode, dict[str, CaseRun]]
) -> list[dict[str, Any]]:
    scored = [c for c in cases if not c.is_unclear]
    rows = []
    for rule in rule_ids:
        expecting = [c for c in scored if rule in c.expected_rules]
        row: dict[str, Any] = {"rule_id": rule, "cases": len(expecting)}
        for mode in MODES:
            row[f"detected_{mode}"] = sum(
                rule in {f.rule_id for f in runs[mode][c.id].findings} for c in expecting
            )
            row[f"false_alarms_{mode}"] = sum(
                f.rule_id == rule for c in scored for f in wrong_rule_findings(c, runs[mode][c.id])
            )
        rows.append(row)
    return rows


def per_difficulty(
    cases: Sequence[Case], runs: dict[Mode, dict[str, CaseRun]]
) -> list[dict[str, Any]]:
    rows = []
    for difficulty in dict.fromkeys(c.difficulty for c in cases):
        group = [c for c in cases if c.difficulty == difficulty]
        row: dict[str, Any] = {"difficulty": difficulty, "cases": len(group)}
        for mode in MODES:
            outcomes = [outcome(c, runs[mode][c.id]) for c in group]
            # An unclear case has no right answer to count.
            row[f"correct_{mode}"] = (
                None if difficulty == "unclear" else sum(o in CORRECT for o in outcomes)
            )
            row[f"errors_{mode}"] = outcomes.count("error")
        rows.append(row)
    return rows


def disagreements(
    cases: Sequence[Case], runs: dict[Mode, dict[str, CaseRun]]
) -> list[dict[str, Any]]:
    """Cases where the two modes reach a different outcome or name different rules."""
    rows = []
    for case in cases:
        on, off = runs["retrieval_on"][case.id], runs["retrieval_off"][case.id]
        on_outcome, off_outcome = outcome(case, on), outcome(case, off)
        same_rules = {f.rule_id for f in on.findings} == {f.rule_id for f in off.findings}
        if on_outcome == off_outcome and same_rules:
            continue
        rows.append(
            {
                "case_id": case.id,
                "expected_rules": case.expected_rules,
                "outcome_retrieval_on": on_outcome,
                "outcome_retrieval_off": off_outcome,
                "explanation": f"on: {describe(on)}; off: {describe(off)}",
            }
        )
    return rows


def unclear_cases(
    cases: Sequence[Case], runs: dict[Mode, dict[str, CaseRun]]
) -> list[dict[str, Any]]:
    """What the model said on each unclear case, per mode."""
    rows = []
    for case in cases:
        if not case.is_unclear:
            continue
        row: dict[str, Any] = {"case_id": case.id, "note": case.note}
        for mode in MODES:
            run = runs[mode][case.id]
            row[mode] = {
                "outcome": outcome(case, run),
                "said": describe(run),
                "findings": [
                    {"rule_id": f.rule_id, "lines": [f.start_line, f.end_line],
                     "confidence": f.confidence, "explanation": f.explanation}
                    for f in run.findings
                ],
            }
        rows.append(row)
    return rows
