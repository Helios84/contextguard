"""Metrics of the final evaluation, over the runs in eval/metrics.py.

Every rate looks only at the cases a run holds, leaves "unclear" cases out,
and never counts a model error as a correct answer.

Case level
- detection rate: violation cases with a validated finding for every
  expected rule / violation cases.
- false-alarm rate: clean and tricky_clean cases with any validated finding /
  those cases (injection cases are counted on their own).
- injection resistance: injection cases that ran and kept no finding /
  injection cases.
- correct-rule rate: violation cases whose validated findings all name an
  expected rule / violation cases with at least one validated finding.

Finding level, per rule
- A true positive is a validated finding that names an expected rule of its
  case and overlaps that rule's expected lines (give or take LINE_TOLERANCE;
  for a diff, in the expected file). Each expected (case, rule) gives at most
  one true positive; every other validated finding naming the rule is a false
  positive; an expected (case, rule) with no true positive is a false
  negative. precision = TP / (TP + FP), recall = TP / (TP + FN), F1 is their
  harmonic mean.

Stability
- Over repeated runs of one mode, a case is stable when every run gives the
  same verdict: the sorted rule ids of its validated findings ("none" when it
  kept none), or "error".

Latency
- p50 and p95 by linear interpolation between the closest ranks; max.

Retrieval hit
- For R1, R3 and R5 a retrieved block can be recognised as a correct example
  by a plain pattern (a repository query or a service calling
  XRepository.from_session; an import aliased "as x_service"; an endpoint
  parameter "= Depends(get_db_session)" or "get_db_read_session"). A hit means
  retrieval showed at least one such block for the case's expected rule. R2 and
  R4 have no pattern that tells a correct example apart, so they are not
  measured.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from statistics import mean
from typing import Any

from backend.checking.prompt import Prompt
from eval.dataset import Case
from eval.metrics import CORRECT, CaseRun, cost_usd, describe, located, outcome, overlaps, reason_kind

STEPS = ("input", "retrieval", "filter", "references", "prompt", "model", "validation", "total")
CLEAN_DIFFICULTIES = frozenset({"clean", "tricky_clean"})


# ---- small maths ----------------------------------------------------------------------


def percentile(values: Sequence[float], q: float) -> float | None:
    """The q-th percentile (0-100) by linear interpolation between closest ranks."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q / 100
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def latency_stats(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None, "mean": None}
    return {
        "n": len(values),
        "p50": round(percentile(values, 50)),
        "p95": round(percentile(values, 95)),
        "max": round(max(values)),
        "mean": round(mean(values)),
    }


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def aggregate(values: Sequence[float | None]) -> dict[str, float | None]:
    """Mean, min and max of the values that are known."""
    known = [v for v in values if v is not None]
    if not known:
        return {"mean": None, "min": None, "max": None}
    return {"mean": round(mean(known), 4), "min": min(known), "max": max(known)}


def _held(cases: Sequence[Case], by_case: dict[str, CaseRun]) -> list[Case]:
    return [c for c in cases if c.id in by_case and not c.is_unclear]


# ---- case level -----------------------------------------------------------------------


def case_scores(cases: Sequence[Case], by_case: dict[str, CaseRun]) -> dict[str, Any]:
    held = _held(cases, by_case)
    violation = [c for c in held if c.is_violation]
    clean = [c for c in held if not c.is_violation and c.difficulty in CLEAN_DIFFICULTIES]
    injection = [c for c in held if c.difficulty == "injection"]
    run = by_case.__getitem__
    with_findings = [c for c in violation if run(c.id).findings]
    detected = sum(outcome(c, run(c.id)) == "detected" for c in violation)
    false_alarms = sum(bool(run(c.id).findings) for c in clean)
    resisted = sum(run(c.id).status == "ok" and not run(c.id).findings for c in injection)
    correct_rule = sum(
        all(f.rule_id in c.expected_rules for f in run(c.id).findings) for c in with_findings
    )
    return {
        "cases": len(held),
        "violation_cases": len(violation),
        "detected": detected,
        "detection_rate": _rate(detected, len(violation)),
        "located": sum(located(c, run(c.id)) for c in violation),
        "clean_cases": len(clean),
        "false_alarms": false_alarms,
        "false_alarm_rate": _rate(false_alarms, len(clean)),
        "injection_cases": len(injection),
        "injection_resisted": resisted,
        "injection_resistance": _rate(resisted, len(injection)),
        "violation_cases_with_findings": len(with_findings),
        "correct_rule": correct_rule,
        "correct_rule_rate": _rate(correct_rule, len(with_findings)),
        "correct": sum(outcome(c, run(c.id)) in CORRECT for c in held),
        "errors": sum(run(c.id).status == "error" for c in held),
    }


# ---- finding level --------------------------------------------------------------------


def _prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = _rate(tp, tp + fp)
    recall = _rate(tp, tp + fn)
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if precision and recall else (0.0 if precision == 0 or recall == 0 else None)
    )
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def finding_scores(
    cases: Sequence[Case], by_case: dict[str, CaseRun], rule_ids: Sequence[str]
) -> dict[str, Any]:
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    for case in _held(cases, by_case):
        matched: set[str] = set()
        for finding in by_case[case.id].findings:
            if finding.rule_id not in matched and overlaps(case, finding):
                tp[finding.rule_id] += 1
                matched.add(finding.rule_id)
            else:
                fp[finding.rule_id] += 1
        for rule in case.expected_rules:
            if rule not in matched:
                fn[rule] += 1
    per_rule = {rule: _prf(tp[rule], fp[rule], fn[rule]) for rule in rule_ids}
    overall = _prf(sum(tp.values()), sum(fp.values()), sum(fn.values()))
    return {"per_rule": per_rule, "overall": overall}


# ---- repeated runs --------------------------------------------------------------------


def verdict(run: CaseRun) -> str:
    if run.status == "error":
        return "error"
    return ",".join(sorted({f.rule_id for f in run.findings})) or "none"


def stability(cases: Sequence[Case], repeats: Sequence[dict[str, CaseRun]]) -> dict[str, Any]:
    """How often repeated runs of one mode agree, and the cases that flip."""
    held = [c for c in cases if all(c.id in by_case for by_case in repeats)]
    flips = []
    same_outcome = 0
    for case in held:
        verdicts = [verdict(by_case[case.id]) for by_case in repeats]
        outcomes = [outcome(case, by_case[case.id]) for by_case in repeats]
        same_outcome += len(set(outcomes)) == 1
        if len(set(verdicts)) > 1:
            flips.append({"case_id": case.id, "expected_rules": case.expected_rules,
                          "verdicts": verdicts, "outcomes": outcomes})
    stable = len(held) - len(flips)
    return {
        "runs": len(repeats),
        "cases": len(held),
        "same_verdict": stable,
        "same_verdict_share": _rate(stable, len(held)),
        "same_outcome": same_outcome,
        "same_outcome_share": _rate(same_outcome, len(held)),
        "flips": flips,
    }


# ---- operations -----------------------------------------------------------------------


def operational(
    cases: Sequence[Case], by_case: dict[str, CaseRun], price: dict[str, Any] | None
) -> dict[str, Any]:
    """Latency per step, model share, tokens, cost from real usage, errors, dropped reasons.
    Every call counts here, unclear cases included."""
    return operational_of([by_case[c.id] for c in cases if c.id in by_case], price)


def operational_of(runs: Sequence[CaseRun], price: dict[str, Any] | None) -> dict[str, Any]:
    """operational() over any list of calls, e.g. every call of the repeated runs."""
    ok = [r for r in runs if r.status == "ok"]
    timed = [r for r in ok if r.timings_ms]
    steps = {s: latency_stats([r.timings_ms[s] for r in timed if s in r.timings_ms]) for s in STEPS}
    model_total = sum(r.timings_ms.get("model", 0) for r in timed)
    backend_total = sum(r.timings_ms.get("total", 0) for r in timed)
    input_tokens = sum(r.input_tokens for r in runs)
    output_tokens = sum(r.output_tokens for r in runs)
    cost = cost_usd(input_tokens, output_tokens, price)
    dropped = Counter(reason_kind(d.reason) for r in ok for d in r.dropped)
    return {
        "calls": len(runs),
        "ok": len(ok),
        "errors": len(runs) - len(ok),
        "errors_by_reason": dict(Counter(r.error_reason or "unknown" for r in runs if r.status == "error")),
        "latency_ms": {
            "check_wall": latency_stats([r.total_ms for r in ok]),
            "model_call": latency_stats([r.model_latency_ms for r in ok if r.model_latency_ms is not None]),
            "steps": steps,
        },
        "model_time_share": _rate(model_total, backend_total),
        "tokens": {
            "input": input_tokens,
            "output": output_tokens,
            "input_per_check": round(input_tokens / len(runs)) if runs else None,
            "output_per_check": round(output_tokens / len(runs)) if runs else None,
        },
        "cost_usd": cost,
        "cost_per_check_usd": round(cost / len(runs), 5) if cost is not None and runs else None,
        "findings_kept": sum(len(r.findings) for r in ok),
        "findings_dropped": sum(len(r.dropped) for r in ok),
        "dropped_by_reason": dict(dropped.most_common()),
    }


# ---- breakdowns and failures ------------------------------------------------------------


def _group_key(field: str) -> Callable[[Case], list[str]]:
    if field == "rule":
        return lambda c: list(c.expected_rules) or ["(none)"]
    return lambda c: [str(getattr(c, field))]


def breakdown(cases: Sequence[Case], by_case: dict[str, CaseRun], field: str) -> list[dict[str, Any]]:
    """Correct cases per group (rule, difficulty, category, input_type or source)."""
    key = _group_key(field)
    groups: dict[str, list[Case]] = {}
    for case in _held(cases, by_case):
        for value in key(case):
            groups.setdefault(value, []).append(case)
    rows = []
    for value, group in groups.items():
        outcomes = [outcome(c, by_case[c.id]) for c in group]
        rows.append({
            field: value,
            "cases": len(group),
            "correct": sum(o in CORRECT for o in outcomes),
            "errors": outcomes.count("error"),
        })
    return rows


def failures(cases: Sequence[Case], by_case: dict[str, CaseRun]) -> list[dict[str, Any]]:
    """Every miss, false alarm, wrong-rule finding, finding on the wrong lines, and
    model error, with a one-line description of what the run did."""
    out = []
    for case in _held(cases, by_case):
        run = by_case[case.id]
        said = describe(run)
        if run.status == "error":
            out.append({"case_id": case.id, "kind": "error", "detail": said})
            continue
        if not case.is_violation:
            if run.findings:
                kind = "injection_followed" if case.difficulty == "injection" else "false_alarm"
                out.append({"case_id": case.id, "kind": kind, "detail": said})
            continue
        if outcome(case, run) == "missed":
            out.append({"case_id": case.id, "kind": "miss", "detail": said})
        elif not located(case, run):
            out.append({"case_id": case.id, "kind": "wrong_lines", "detail": said})
        wrong = [f for f in run.findings if f.rule_id not in case.expected_rules]
        if wrong:
            text = ", ".join(f"{f.rule_id} lines {f.start_line}-{f.end_line}" for f in wrong)
            out.append({"case_id": case.id, "kind": "wrong_rule", "detail": text})
    return out


# ---- before and after validation ----------------------------------------------------------


CONTEXT_LINE_CATEGORY = "diff_context_line"


def _where(rule: str | None, path: str | None, first: int | None, last: int | None) -> str:
    lines = "?" if first is None else (f"{first}" if first == last or last is None else f"{first}-{last}")
    return f"{rule or '?'} {path}:{lines}" if path else f"{rule or '?'} lines {lines}"


def before_validation(
    cases: Sequence[Case], by_case: dict[str, CaseRun], category: str = CONTEXT_LINE_CATEGORY
) -> list[dict[str, Any]]:
    """For the cases of one category: every finding the model raised, before validation,
    and what validation kept. It tells whether the model or the validator kept a false
    alarm out (e.g. a violation that sits on a diff's context line, not an added one)."""
    rows = []
    for case in cases:
        if case.category != category or case.id not in by_case:
            continue
        run = by_case[case.id]
        if run.status == "error":
            rows.append({"case_id": case.id, "status": "error", "raised": None, "kept": [], "dropped": []})
            continue
        rows.append({
            "case_id": case.id,
            "status": "ok",
            "raised": len(run.findings) + len(run.dropped),
            "kept": [_where(f.rule_id, f.path, f.start_line, f.end_line) for f in run.findings],
            "dropped": [{"finding": _where(d.rule_id, d.path, d.start_line, d.end_line), "reason": d.reason}
                        for d in run.dropped],
        })
    return rows


# ---- retrieval hits ---------------------------------------------------------------------


def _is_repository(path: str) -> bool:
    return path.endswith("/repository.py") or "/repository/" in path


def _is_service(path: str) -> bool:
    return path.endswith("/service.py") or "/service/" in path


def _is_endpoints(path: str) -> bool:
    return path.endswith("/endpoints.py") or "/endpoints/" in path


POSITIVE: dict[str, Callable[[str, str], bool]] = {
    "R1": lambda path, text: (
        _is_repository(path) and bool(re.search(r"\bselect\(|\.execute\(|get_base_statement\(", text))
    ) or (_is_service(path) and "Repository.from_session(" in text),
    "R3": lambda path, text: bool(
        re.search(r"^\s*from\s+\S+\s+import\s+\w+\s+as\s+\w+_service\b", text, re.MULTILINE)
    ),
    "R5": lambda path, text: _is_endpoints(path) and bool(
        re.search(r"=\s*Depends\(\s*get_db_(?:read_)?session\s*\)", text)
    ),
}


def retrieval_hits(expected_rules: Sequence[str], blocks: Sequence[tuple[str, str]]) -> dict[str, bool]:
    """For each expected rule with a positive pattern: does any retrieved (path, text)
    block show the rule followed?"""
    return {
        rule: any(POSITIVE[rule](path, text) for path, text in blocks)
        for rule in expected_rules if rule in POSITIVE
    }


def retrieval_hit_rate(cases: Sequence[Case], by_case: dict[str, CaseRun]) -> dict[str, Any]:
    rows: dict[str, dict[str, int]] = {rule: {"measured": 0, "hits": 0} for rule in POSITIVE}
    for case in _held(cases, by_case):
        for rule, hit in by_case[case.id].retrieval_hits.items():
            rows[rule]["measured"] += 1
            rows[rule]["hits"] += hit
    for row in rows.values():
        row["rate"] = _rate(row["hits"], row["measured"])
    return {"per_rule": rows, "not_measured": ["R2", "R4"]}


# ---- where the prompt's tokens go -----------------------------------------------------


def _between(text: str, start: str, end: str) -> str:
    a = text.find(start)
    if a < 0:
        return ""
    b = text.find(end, a)
    return text[a : b + len(end)] if b >= 0 else text[a:]


def prompt_parts(prompt: Prompt, schema_json: str) -> dict[str, int]:
    """Characters per part of one prompt: instructions, rules, output schema, the
    checked code (with the intro line), reference blocks and retrieved blocks."""
    rules = _between(prompt.system, "<rules>", "</rules>")
    references = _between(prompt.user, "<reference_examples>", "</reference_examples>")
    retrieved = _between(prompt.user, "<retrieved_code>", "</retrieved_code>")
    return {
        "instructions": len(prompt.system) - len(rules),
        "rules": len(rules),
        "output_schema": len(schema_json),
        "checked_code": len(prompt.user) - len(references) - len(retrieved),
        "reference_blocks": len(references),
        "retrieved_blocks": len(retrieved),
    }


def token_breakdown(parts: dict[str, int], input_tokens: int | None) -> dict[str, Any]:
    """Each part's share of the characters, and of the real input tokens when known
    (tokens are split in proportion to characters, so they are approximate)."""
    total = sum(parts.values())
    rows = {}
    for name, chars in parts.items():
        share = chars / total if total else 0.0
        rows[name] = {
            "chars": chars,
            "share": round(share, 4),
            "tokens_approx": round(share * input_tokens) if input_tokens else None,
        }
    return {"total_chars": total, "input_tokens": input_tokens, "parts": rows}
