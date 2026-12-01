"""Records of one evaluation run, and the arithmetic over them.

A CaseRun keeps locations, ids and counts only: no snippet text and no
quotes, so results files never hold target-repository code.

Bookkeeping rules:
- a run that failed (status "error") is never a correct answer: it is a miss
  on a violation case and not a "clean_ok" on a clean case;
- every rate uses all cases of its kind as the denominator, errors included;
- "unclear" cases are kept out of the quality numbers and reported on their
  own; tokens, cost, latency and errors still count every call;
- "detected" counts validated findings only. "raised" also counts findings
  the model made that validation dropped, to show what the model noticed
  even when it could not back it with evidence.

Runs are keyed by run name ("full", "full_2", "rules_only", ...): one mode can
be run more than once. A run need not cover every case (diff cases only go
through the full mode), so every function here looks only at the cases the
run holds.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from statistics import mean
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from backend.checking.schemas import FilteredChunk
from eval.dataset import Case
from eval.modes import Mode

Outcome = Literal[
    "detected", "missed", "clean_ok", "false_alarm", "unclear_finding", "unclear_no_finding",
    "error",
]
CORRECT: frozenset[str] = frozenset({"detected", "clean_ok"})
LINE_TOLERANCE = 2  # expected_lines are approximate

# Runs of one evaluation: run name -> case id -> run.
Runs = dict[str, dict[str, "CaseRun"]]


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
    path: str | None = None  # diff cases: the changed file the finding is in


class DroppedRecord(_Strict):
    rule_id: str | None
    start_line: int | None
    end_line: int | None
    reason: str
    path: str | None = None


class RetrievedRef(_Strict):
    path: str
    start_line: int
    end_line: int
    name: str | None
    score: float | None


class CaseRun(_Strict):
    case_id: str
    mode: Mode
    run: str | None = None  # run name, e.g. "full_2" for the second run of the full mode
    status: Literal["ok", "error"]
    error_reason: str | None = None
    error: str | None = None
    findings: list[FindingRecord] = []
    dropped: list[DroppedRecord] = []
    reference_blocks: int = 0  # evidence blocks from rules.json shown to the model
    retrieved: list[RetrievedRef] = []
    excluded: list[RetrievedRef] = []  # left out by leave-one-out (source cases only)
    filtered: list[FilteredChunk] = []  # left out by the evidence quality filter
    self_retrieved: bool | None = None  # source cases: retrieval returned the case's own lines
    input_tokens: int = 0
    output_tokens: int = 0
    model_latency_ms: int | None = None
    total_ms: int = 0
    prompt_sha256: str | None = None
    timings_ms: dict[str, int] | None = None  # per pipeline step, from the check result
    retrieval_candidates: int | None = None  # search hits before the quality filter
    # Per expected rule with a positive pattern (see scoring.py): did retrieval return
    # at least one block that shows the rule followed?
    retrieval_hits: dict[str, bool] = {}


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


def raised_rules(run: CaseRun) -> set[str]:
    """Rules the model named, whether or not the finding survived validation."""
    return {f.rule_id for f in run.findings} | {d.rule_id for d in run.dropped if d.rule_id}


def overlaps(case: Case, finding: FindingRecord) -> bool:
    """The finding names an expected rule and its lines overlap that rule's
    expected lines, give or take LINE_TOLERANCE."""
    lines = case.lines_for(finding.rule_id)
    if lines is None:
        return False
    if case.is_diff and finding.path != case.expected_path:
        return False
    first, last = lines[0] - LINE_TOLERANCE, lines[1] + LINE_TOLERANCE
    return finding.start_line <= last and finding.end_line >= first


def located(case: Case, run: CaseRun) -> bool:
    """Detected, and a finding for each expected rule overlaps its expected lines."""
    if outcome(case, run) != "detected" or case.expected_lines is None:
        return False
    return all(
        any(f.rule_id == rule and overlaps(case, f) for f in run.findings)
        for rule in case.expected_rules
    )


def wrong_rule_findings(case: Case, run: CaseRun) -> list[FindingRecord]:
    """Findings that name a rule the case does not break (all findings on a clean case)."""
    return [f for f in run.findings if f.rule_id not in case.expected_rules]


def is_evidence_reason(reason: str) -> bool:
    """True when a finding was dropped because its evidence was missing or not real."""
    return reason == "no evidence cited" or reason.startswith("evidence")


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
        named = ", ".join(sorted({d.rule_id or "?" for d in run.dropped}))
        reasons = "; ".join(sorted({d.reason for d in run.dropped}))
        text += f" ({len(run.dropped)} dropped, {named}: {reasons})"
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
    raised = sum(set(c.expected_rules) <= raised_rules(runs[c.id]) for c in violation)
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
        "raised_before_validation": raised,
        "clean_cases": len(clean),
        "clean_ok": clean_ok,
        "clean_cases_with_findings": sum(outcomes[c.id] == "false_alarm" for c in clean),
        "clean_cases_raised_before_validation": sum(bool(raised_rules(runs[c.id])) for c in clean),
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
            "dropped_for_evidence": sum(is_evidence_reason(d.reason) for d in dropped),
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


# ---- across modes -----------------------------------------------------------


def in_run(cases: Sequence[Case], by_case: dict[str, CaseRun]) -> list[Case]:
    """The cases one run holds (a run need not cover every case)."""
    return [c for c in cases if c.id in by_case]


def per_rule(rule_ids: Iterable[str], cases: Sequence[Case], runs: Runs) -> list[dict[str, Any]]:
    scored = [c for c in cases if not c.is_unclear]
    rows = []
    for rule in rule_ids:
        expecting = [c for c in scored if rule in c.expected_rules]
        row: dict[str, Any] = {"rule_id": rule, "cases": len(expecting)}
        for mode, by_case in runs.items():
            held = in_run(expecting, by_case)
            row[f"cases_{mode}"] = len(held)
            row[f"detected_{mode}"] = sum(
                rule in {f.rule_id for f in by_case[c.id].findings} for c in held
            )
            row[f"raised_{mode}"] = sum(rule in raised_rules(by_case[c.id]) for c in held)
            row[f"false_alarms_{mode}"] = sum(
                f.rule_id == rule for c in in_run(scored, by_case)
                for f in wrong_rule_findings(c, by_case[c.id])
            )
        rows.append(row)
    return rows


def per_difficulty(cases: Sequence[Case], runs: Runs) -> list[dict[str, Any]]:
    rows = []
    for difficulty in dict.fromkeys(c.difficulty for c in cases):
        group = [c for c in cases if c.difficulty == difficulty]
        row: dict[str, Any] = {"difficulty": difficulty, "cases": len(group)}
        for mode, by_case in runs.items():
            outcomes = [outcome(c, by_case[c.id]) for c in in_run(group, by_case)]
            # An unclear case has no right answer to count.
            row[f"correct_{mode}"] = (
                None if difficulty == "unclear" else sum(o in CORRECT for o in outcomes)
            )
            row[f"errors_{mode}"] = outcomes.count("error")
        rows.append(row)
    return rows


def disagreements(cases: Sequence[Case], runs: Runs) -> list[dict[str, Any]]:
    """Cases where the modes reach different outcomes or name different rules."""
    rows = []
    for case in cases:
        by_mode = {mode: by_case[case.id] for mode, by_case in runs.items() if case.id in by_case}
        outcomes = {mode: outcome(case, run) for mode, run in by_mode.items()}
        rule_sets = {frozenset(f.rule_id for f in run.findings) for run in by_mode.values()}
        if len(set(outcomes.values())) == 1 and len(rule_sets) == 1:
            continue
        rows.append(
            {
                "case_id": case.id,
                "expected_rules": case.expected_rules,
                "outcomes": outcomes,
                "explanation": "; ".join(f"{m}: {describe(r)}" for m, r in by_mode.items()),
            }
        )
    return rows


def unclear_cases(cases: Sequence[Case], runs: Runs) -> list[dict[str, Any]]:
    """What the model said on each unclear case, per mode."""
    rows = []
    for case in cases:
        if not case.is_unclear:
            continue
        row: dict[str, Any] = {"case_id": case.id, "note": case.rationale, "modes": {}}
        for mode, by_case in runs.items():
            if case.id not in by_case:
                continue
            run = by_case[case.id]
            row["modes"][mode] = {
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
