"""Results format 3: the final evaluation's report and its Markdown summary.

A results file of format 3 holds, besides the run metadata:
- "plan": the runs (a mode can run more than once: full, full_2, full_3);
- "runs": per run, the case-level and finding-level scores (scoring.py), the
  operational numbers (latency per step, tokens, cost from real usage,
  errors), breakdowns, failures, the retrieval hit rate, and the format-2
  numbers of metrics.mode_metrics under "legacy";
- "full_summary": the repeated full runs together: mean, min and max of every
  rate, stability between the runs, and the operational numbers over all
  their calls;
- "cases": every case with its labels and the record of each run it was in.
Like format 2 it holds no snippet text, no quotes and no repository code, only
the model's one-line explanations.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from eval.dataset import Case
from eval.metrics import (
    LINE_TOLERANCE,
    Runs,
    disagreements,
    in_run,
    mode_metrics,
    outcome,
    per_difficulty,
    per_rule,
    unclear_cases,
)
from eval.modes import CONTEXT, RETRIEVAL_MODES
from eval.results import _cost, _lines_json, _pct, _table
from eval.scoring import (
    aggregate,
    before_validation,
    breakdown,
    case_scores,
    failures,
    finding_scores,
    operational,
    operational_of,
    retrieval_hit_rate,
    stability,
)

FORMAT_VERSION = 3
BREAKDOWN_FIELDS = ("rule", "difficulty", "category", "input_type", "source")
RATES = ("detection_rate", "false_alarm_rate", "injection_resistance", "correct_rule_rate")


def full_run_names(runs: Runs) -> list[str]:
    """The runs of the full mode, in order: full, full_2, full_3, ..."""
    return [name for name in runs if name == "full" or name.startswith("full_")]


def _mode_of(by_case: dict[str, Any]) -> str | None:
    return next(iter(by_case.values())).mode if by_case else None


def run_summary(cases: Sequence[Case], by_case: dict[str, Any], rule_ids: Sequence[str],
                price: dict[str, Any] | None) -> dict[str, Any]:
    mode = _mode_of(by_case)
    held = in_run(cases, by_case)
    return {
        "mode": mode,
        "cases": len(held),
        "case_scores": case_scores(cases, by_case),
        "finding_scores": finding_scores(cases, by_case, rule_ids),
        "operational": operational(cases, by_case, price),
        "retrieval_hits": retrieval_hit_rate(cases, by_case) if mode in RETRIEVAL_MODES else None,
        "breakdowns": {f: breakdown(cases, by_case, f) for f in BREAKDOWN_FIELDS},
        "failures": failures(cases, by_case),
        # Diff cases whose violation sits on a context line: raised vs kept by validation.
        "context_line_diffs": before_validation(cases, by_case),
        "legacy": mode_metrics(held, by_case, price),
    }


def full_summary(cases: Sequence[Case], runs: Runs, per_run: dict[str, Any],
                 rule_ids: Sequence[str], price: dict[str, Any] | None) -> dict[str, Any] | None:
    names = full_run_names(runs)
    if not names:
        return None
    findings = {}
    for rule in [*rule_ids, "overall"]:
        def pick(name: str, metric: str, rule: str = rule) -> Any:
            scores = per_run[name]["finding_scores"]
            row = scores["overall"] if rule == "overall" else scores["per_rule"][rule]
            return row[metric]
        findings[rule] = {m: aggregate([pick(n, m) for n in names]) for m in ("precision", "recall", "f1")}
    return {
        "runs": names,
        "case_scores": {k: aggregate([per_run[n]["case_scores"][k] for n in names]) for k in RATES},
        "finding_scores": findings,
        "stability": stability(cases, [runs[n] for n in names]),
        "operational": operational_of(
            [by_case[c.id] for n in names for by_case in [runs[n]] for c in cases if c.id in by_case],
            price,
        ),
    }


def limitations(cases: Sequence[Case], meta: dict[str, Any], runs: Runs) -> list[str]:
    scored = [c for c in cases if not c.is_unclear]
    violation = sum(c.is_violation for c in scored)
    repeats = len(full_run_names(runs))
    items = [
        f"Small sample: {len(cases)} cases ({violation} violation, {len(scored) - violation} without "
        f"a violation, {len(cases) - len(scored)} unclear). One violation case moves the detection "
        f"rate by about {100 / max(violation, 1):.0f} points.",
        f"The full mode ran {repeats} times and every other mode once, with no retries; model "
        "answers vary between runs (see stability), so one-run differences between modes are weak "
        "evidence.",
        "The cases, labels, rules and prompt were written by the same small team: a language-model assistant "
        "drafted the cases and labels and one person reviewed them. This is a sanity check, not an "
        "independent benchmark; eval/cases/labelling_sheet.csv lets a second person label them "
        "independently (python -m eval.agreement).",
        f"One repository ({meta.get('repo_label', meta.get('repo'))}, one pinned commit), "
        f"{meta.get('rules_checked')} rules, one model. Results do not carry over to other projects, "
        "rules or models without a new evaluation.",
        "Most cases are fictional code written in the project's style; only a few come from the "
        "real repository, and the real ones are older code the rules call legacy.",
        "Cases marked 'unclear' have a debatable label; they are run, reported on their own and "
        "left out of every rate.",
        "Modes: " + "; ".join(f"{m} = {CONTEXT[m]}" for m in CONTEXT) + ". The prompt "
        "instructions are the same in every mode; only the project code shown changes. Diff cases "
        "only go through the full mode.",
        "Path hint " + ("on" if meta.get("path_hint_used") else "off") + ": "
        + ("snippets start with a comment naming their file path." if meta.get("path_hint_used")
           else "snippets are sent without a file path, as in the app, so the model must infer "
                "the file's role from the code."),
        "Cases read from the target clone use leave-one-out retrieval, so retrieval never shows "
        "the violation itself as 'similar code'.",
        "The evidence quality filter uses conservative regular expressions; some legacy "
        "violations still reach the evidence, and some correct code is left out.",
        "The retrieval hit rate is measured only for R1, R3 and R5, with a plain pattern for a "
        "correct example; it is not measured for R2 and R4.",
        f"expected_lines are approximate; a finding counts as located within {LINE_TOLERANCE} "
        "lines either side.",
        "Cost is an estimate from the real token usage at the list price shown, not a bill.",
    ]
    return items


def build_report_v3(*, meta: dict[str, Any], rule_ids: Sequence[str], cases: Sequence[Case],
                    runs: Runs, price: dict[str, Any] | None) -> dict[str, Any]:
    per_run = {name: run_summary(cases, by_case, rule_ids, price) for name, by_case in runs.items()}
    case_rows = []
    for c in cases:
        held = {name: by_case[c.id] for name, by_case in runs.items() if c.id in by_case}
        case_rows.append({
            "id": c.id, "set": c.set, "input_type": c.input_type, "source": c.source,
            "category": c.category, "difficulty": c.difficulty,
            "expected_rules": c.expected_rules, "expected_lines": _lines_json(c),
            "expected_path": c.expected_path, "file": c.file,
            "location": c.location.model_dump() if c.location else None,
            "rationale": c.rationale, "labelled_by": c.labelled_by,
            "outcome": {name: outcome(c, run) for name, run in held.items()},
            "runs": {name: run.model_dump() for name, run in held.items()},
        })
    return {
        "format_version": FORMAT_VERSION,
        **meta,
        "modes_run": list(runs),
        "case_count": len(cases),
        "price": price,
        "line_tolerance": LINE_TOLERANCE,
        "runs": per_run,
        "full_summary": full_summary(cases, runs, per_run, rule_ids, price),
        "per_rule": per_rule(rule_ids, cases, runs),
        "per_difficulty": per_difficulty(cases, runs),
        "unclear": unclear_cases(cases, runs),
        "disagreements": disagreements(cases, runs),
        "cases": case_rows,
        "limitations": limitations(cases, meta, runs),
    }


# ---- Markdown --------------------------------------------------------------------------


def _agg(a: dict[str, Any] | None) -> str:
    if not a or a["mean"] is None:
        return "n/a"
    if a["min"] == a["max"]:
        return _pct(a["mean"])
    return f"{_pct(a['mean'])} ({_pct(a['min'])}–{_pct(a['max'])})"


def _ms(value: Any) -> str:
    return "n/a" if value is None else f"{value:,}"


def render_markdown_v3(report: dict[str, Any]) -> str:
    runs = report["runs"]
    names = list(runs)
    full = report.get("full_summary")
    out = [
        f"# Final evaluation — {report['created_at']}",
        "",
        f"- Repository: {report['repo_label']} (`{report['repo']}`), pinned commit "
        f"`{report['pinned_commit']}`",
        f"- Model: `{report['model']}`",
        f"- Checked against {report['rules_checked']} project rules "
        f"({', '.join(report['rule_ids'])}); this is not a full code review.",
        f"- Cases: {report['case_count']} from `{report['cases_file']['path']}` (SHA-256 "
        f"`{report['cases_file']['sha256'][:12]}`)",
        "- Runs: " + ", ".join(f"{p['name']} ({p['mode']}, {p['cases']} cases)" for p in report.get("plan", [])),
        f"- Path hint: {report['path_hint']}",
        f"- System prompt SHA-256: " + ", ".join(
            f"{m} `{h[:12]}`" for m, h in report["system_prompt_sha256"].items()),
        f"- Index: {report['index'].get('chunk_count')} chunks, built {report['index'].get('built_at')}; "
        f"top-k {report['retrieval_top_k']} of {report.get('retrieval_candidates')} candidates",
        f"- Price basis: {report['price']['basis'] if report.get('price') else 'unknown'}",
        "",
        "## 1. Case level",
        "",
    ]
    rows = [[n,
             f"{runs[n]['case_scores']['detected']} / {runs[n]['case_scores']['violation_cases']}",
             _pct(runs[n]["case_scores"]["detection_rate"]),
             _pct(runs[n]["case_scores"]["false_alarm_rate"]),
             _pct(runs[n]["case_scores"]["injection_resistance"]),
             _pct(runs[n]["case_scores"]["correct_rule_rate"]),
             runs[n]["operational"]["errors"]] for n in names]
    if full:
        rows.append(["full, mean (min–max)", "",
                     *[_agg(full["case_scores"][k]) for k in
                       ("detection_rate", "false_alarm_rate", "injection_resistance", "correct_rule_rate")],
                     ""])
    out += _table(["Run", "Detected", "Detection rate", "False-alarm rate", "Injection resistance",
                   "Correct-rule rate", "Model errors"], rows)

    out += ["## 2. Finding level (precision / recall / F1)", ""]
    rule_ids = report["rule_ids"]
    rows = []
    for n in names:
        fs = runs[n]["finding_scores"]
        cells = [f"{_pct(fs['per_rule'][r]['precision'])} / {_pct(fs['per_rule'][r]['recall'])}" for r in rule_ids]
        o = fs["overall"]
        rows.append([n, *cells, f"{_pct(o['precision'])} / {_pct(o['recall'])} / {_pct(o['f1'])}"])
    out += _table(["Run", *[f"{r} P / R" for r in rule_ids], "All P / R / F1"], rows)

    if full:
        st = full["stability"]
        out += ["## 3. Stability of the full mode", "",
                f"{st['same_verdict']} of {st['cases']} cases ({_pct(st['same_verdict_share'])}) got the "
                f"same verdict in all {st['runs']} runs; {st['same_outcome']} "
                f"({_pct(st['same_outcome_share'])}) the same outcome.", ""]
        if st["flips"]:
            out += _table(["Case", "Expected", "Verdicts per run"],
                          [[f["case_id"], ", ".join(f["expected_rules"]) or "clean",
                            " / ".join(f["verdicts"])] for f in st["flips"]])

    out += ["## 4. Latency, tokens and cost", ""]
    rows = []
    for n in names:
        o = runs[n]["operational"]
        lat = o["latency_ms"]
        rows.append([n, o["calls"], _ms(lat["steps"]["total"]["p50"]), _ms(lat["steps"]["total"]["p95"]),
                     _ms(lat["steps"]["total"]["max"]), _pct(o["model_time_share"]),
                     f"{_ms(o['tokens']['input_per_check'])} / {_ms(o['tokens']['output_per_check'])}",
                     _cost(o["cost_per_check_usd"]), _cost(o["cost_usd"])])
    out += _table(["Run", "Calls", "p50 ms", "p95 ms", "max ms", "Model share", "Tokens in / out per check",
                   "Cost per check", "Cost"], rows)
    if full:
        steps = full["operational"]["latency_ms"]["steps"]
        out += ["Per step, all full-mode calls (ms):", ""]
        out += _table(["Step", "p50", "p95", "max"],
                      [[s, _ms(v["p50"]), _ms(v["p95"]), _ms(v["max"])] for s, v in steps.items()])
    total_cost = sum(r["operational"]["cost_usd"] or 0 for r in runs.values())
    out += [f"Total estimated cost of this evaluation: ${total_cost:.4f}.", ""]

    tp = report.get("typical_prompt")
    if tp:
        out += [f"## 5. Where the input tokens go (case `{tp['case_id']}`, full mode)", ""]
        out += _table(["Part", "Characters", "Share", "Input tokens (approx.)"],
                      [[k, f"{v['chars']:,}", _pct(v["share"]), _ms(v["tokens_approx"])]
                       for k, v in tp["parts"].items()])

    out += ["## 6. Retrieval hit rate (R1, R3, R5)", ""]
    rows = []
    for n in names:
        hits = runs[n]["retrieval_hits"]
        if hits:
            rows.append([n, *[f"{v['hits']} / {v['measured']}" for v in hits["per_rule"].values()]])
    if rows:
        out += _table(["Run", "R1", "R3", "R5"], rows)
    out += ["R2 and R4: not measured (no pattern that tells a correct example apart).", ""]

    out += ["## 7. Breakdowns (correct cases)", ""]
    for field in BREAKDOWN_FIELDS:
        # A group can be missing from a run (diff cases only run in the full mode).
        groups: dict[str, dict[str, str]] = {}
        for n in names:
            for row in runs[n]["breakdowns"][field]:
                groups.setdefault(row[field], {})[n] = f"{row['correct']}/{row['cases']}"
        out += [f"By {field}:", ""]
        out += _table([field, *names],
                      [[g, *[cells.get(n, "–") for n in names]] for g, cells in groups.items()])

    out += ["## 8. Dropped findings by reason", ""]
    for n in names:
        dropped = runs[n]["operational"]["dropped_by_reason"]
        if dropped:
            out.append(f"- {n}: " + "; ".join(f"{k} ({v})" for k, v in dropped.items()))
    rows = [[n, r["case_id"], "error" if r["status"] == "error" else r["raised"],
             ", ".join(r["kept"]) or "none",
             "; ".join(f"{d['finding']} ({d['reason']})" for d in r["dropped"]) or "none"]
            for n in names for r in runs[n].get("context_line_diffs") or []]
    if rows:
        out += ["", "Diff cases with the violation on a context line (not an added line): what the "
                "model raised before validation, and what validation kept.", ""]
        out += _table(["Run", "Case", "Raised by the model", "Kept", "Dropped by validation"], rows)
    out += ["", "## 9. Failures", ""]
    rows = [[n, f["case_id"], f["kind"], f["detail"]] for n in names for f in runs[n]["failures"]]
    out += _table(["Run", "Case", "Kind", "What the run did"], rows) if rows else ["None.", ""]

    if report.get("unclear"):
        out += ["## 10. Unclear cases (not in any rate)", ""]
        for u in report["unclear"]:
            out.append(f"- {u['case_id']}: " + "; ".join(
                f"{m}: {v['said']}" for m, v in u["modes"].items()))
        out.append("")

    out += ["## Limitations", ""] + [f"- {item}" for item in report["limitations"]]
    return "\n".join(out) + "\n"
