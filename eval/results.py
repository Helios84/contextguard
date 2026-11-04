"""Build the results report and write it as two new dated files.

eval/results/<YYYY-MM-DD_HHMM>.json holds everything; the .md file next to
it is a human summary with tables. Files are created with mode "x", so an
existing results file is never overwritten or edited.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT
from eval.dataset import Case
from eval.metrics import (
    LINE_TOLERANCE,
    MODES,
    CaseRun,
    Mode,
    disagreements,
    mode_metrics,
    outcome,
    per_difficulty,
    per_rule,
    unclear_cases,
)

RESULTS_DIR = PROJECT_ROOT / "eval" / "results"
FORMAT_VERSION = 1


class ResultsExist(RuntimeError):
    pass


def stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%d_%H%M")


def result_paths(directory: Path, run_stamp: str) -> tuple[Path, Path]:
    return directory / f"{run_stamp}.json", directory / f"{run_stamp}.md"


def ensure_new(paths: Sequence[Path]) -> None:
    """Fail before any work is done if a results file of this name exists."""
    taken = [p.name for p in paths if p.exists()]
    if taken:
        raise ResultsExist(
            f"Results file(s) {', '.join(taken)} already exist; old results are never "
            "overwritten. Wait a minute and run again."
        )


def write_new(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except FileExistsError:
        raise ResultsExist(f"{path.name} already exists; it was not changed.") from None


def limitations(cases: Sequence[Case]) -> list[str]:
    violation = sum(c.is_violation for c in cases)
    unclear = sum(c.is_unclear for c in cases)
    clean = len(cases) - violation - unclear
    return [
        f"Small sample: {len(cases)} cases ({violation} violation, {clean} clean, {unclear} "
        "unclear). One "
        f"violation case moves the detection rate by about {100 / max(violation, 1):.0f} "
        "points, so a difference of one or two cases between the modes is not strong evidence.",
        "One run per case per mode, no retries. Model answers can vary between runs, so a "
        "repeat may change some outcomes.",
        "The cases, labels, rules and prompt were all written by the same team; this is a "
        "sanity check, not an independent benchmark.",
        "Labels are our judgement. Cases marked 'unclear' have a debatable label; they are "
        "reported on their own and left out of the main rates.",
        "Every snippet starts with a comment naming its file path. This is a hint about the "
        "file's role (service, endpoint, repository); a snippet pasted in the app may not "
        "have it, and results without the hint could be worse.",
        "Cases read from the target clone use leave-one-out retrieval: chunks of the same "
        "file that overlap the case's lines are left out, so the model is not shown the "
        "violation itself as 'similar code'.",
        "Retrieval off removes only the retrieved chunks; the rules and the reference "
        "examples from rules.json stay in the prompt in both modes.",
        f"expected_lines are approximate; 'located' allows {LINE_TOLERANCE} lines either side.",
        "Cost is an estimate from the price basis shown, not a bill.",
    ]


def build_report(
    *,
    meta: dict[str, Any],
    rule_ids: Sequence[str],
    cases: Sequence[Case],
    runs: dict[Mode, dict[str, CaseRun]],
    price: dict[str, Any] | None,
) -> dict[str, Any]:
    case_rows = []
    for c in cases:
        case_rows.append(
            {
                "id": c.id,
                "difficulty": c.difficulty,
                "expected_rules": c.expected_rules,
                "expected_lines": list(c.expected_lines) if c.expected_lines else None,
                "file": c.file,
                "source": c.source.model_dump() if c.source else None,
                "note": c.note,
                "outcome": {m: outcome(c, runs[m][c.id]) for m in MODES},
                "runs": {m: runs[m][c.id].model_dump() for m in MODES},
            }
        )
    return {
        "format_version": FORMAT_VERSION,
        **meta,
        "case_count": len(cases),
        "price": price,
        "line_tolerance": LINE_TOLERANCE,
        "modes": {m: mode_metrics(cases, runs[m], price) for m in MODES},
        "per_rule": per_rule(rule_ids, cases, runs),
        "per_difficulty": per_difficulty(cases, runs),
        "unclear": unclear_cases(cases, runs),
        "disagreements": disagreements(cases, runs),
        "cases": case_rows,
        "limitations": limitations(cases),
    }


# ---- Markdown summary -------------------------------------------------------


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
    return out + [""]


def _count(value: int | None) -> str:
    return "n/a" if value is None else str(value)


def _cost(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def render_markdown(report: dict[str, Any]) -> str:
    on, off = report["modes"]["retrieval_on"], report["modes"]["retrieval_off"]
    index = report.get("index") or {}
    price = report.get("price")
    out = [
        f"# Evaluation: retrieval on vs off — {report['created_at']}",
        "",
        f"- Repository: {report['repo_label']} (`{report['repo']}`), pinned commit "
        f"`{report['pinned_commit']}`",
        f"- Model: `{report['model']}`",
        f"- System prompt SHA-256: `{report['system_prompt_sha256']}` (identical in both modes)",
        f"- Index: {index.get('chunk_count', 'n/a')} chunks, built {index.get('built_at', 'n/a')}, "
        f"embedding `{(index.get('embedding') or {}).get('model', 'n/a')}`; top-k "
        f"{report['retrieval_top_k']}",
        f"- Cases: {report['case_count']} from `{report['cases_file']['path']}` "
        f"(SHA-256 `{report['cases_file']['sha256'][:12]}`)",
        f"- Price basis: {price['basis'] if price else 'unknown model price; cost not estimated'}",
        f"- Checked against {report['rules_checked']} project rules "
        f"({', '.join(report['rule_ids'])}); this is not a full code review.",
        f"- Path hint: {report['path_hint']}",
        f"- Leave-one-out: {report['leave_one_out']}",
        "",
        "## Headline",
        "",
        f"Quality rows use the {on['cases']} scored cases ({on['unclear_cases']} unclear "
        f"case(s) left out, see below). Rows marked 'all calls' use all {on['calls']} calls "
        "of a mode.",
        "",
    ]
    rows = [
        ["Correct cases", f"{on['correct']} / {on['cases']}", f"{off['correct']} / {off['cases']}"],
        [
            "Detection rate (violation cases)",
            f"{on['detected']} / {on['violation_cases']} ({_pct(on['detection_rate'])})",
            f"{off['detected']} / {off['violation_cases']} ({_pct(off['detection_rate'])})",
        ],
        ["…and located near expected lines", on["located"], off["located"]],
        [
            "Clean cases with no finding",
            f"{on['clean_ok']} / {on['clean_cases']}",
            f"{off['clean_ok']} / {off['clean_cases']}",
        ],
        [
            "False alarms: findings on clean cases",
            on["false_alarms"]["findings_on_clean_cases"],
            off["false_alarms"]["findings_on_clean_cases"],
        ],
        [
            "False alarms: wrong-rule findings",
            on["false_alarms"]["wrong_rule_findings_on_violation_cases"],
            off["false_alarms"]["wrong_rule_findings_on_violation_cases"],
        ],
        ['"No confident finding" results', on["no_confident_finding"], off["no_confident_finding"]],
        ["Model errors (never counted as correct), all calls", on["model_errors"], off["model_errors"]],
        [
            "Model findings kept by validation, all calls",
            f"{on['evidence']['kept']} / {on['evidence']['model_findings']} "
            f"({_pct(on['evidence']['pass_rate'])})",
            f"{off['evidence']['kept']} / {off['evidence']['model_findings']} "
            f"({_pct(off['evidence']['pass_rate'])})",
        ],
        [
            "Kept citations: reference / retrieved, all calls",
            f"{on['evidence']['kept_citations_by_source'].get('reference', 0)} / "
            f"{on['evidence']['kept_citations_by_source'].get('retrieved', 0)}",
            f"{off['evidence']['kept_citations_by_source'].get('reference', 0)} / "
            f"{off['evidence']['kept_citations_by_source'].get('retrieved', 0)}",
        ],
        [
            "Tokens in / out, all calls",
            f"{on['tokens']['input']:,} / {on['tokens']['output']:,}",
            f"{off['tokens']['input']:,} / {off['tokens']['output']:,}",
        ],
        ["Cost estimate, all calls", _cost(on["cost_usd"]), _cost(off["cost_usd"])],
        [
            "Model latency mean / max (ms), all calls",
            f"{on['latency_ms']['model']['mean']} / {on['latency_ms']['model']['max']}",
            f"{off['latency_ms']['model']['mean']} / {off['latency_ms']['model']['max']}",
        ],
        [
            "Total time per case mean / max (ms), all calls",
            f"{on['latency_ms']['total']['mean']} / {on['latency_ms']['total']['max']}",
            f"{off['latency_ms']['total']['mean']} / {off['latency_ms']['total']['max']}",
        ],
    ]
    out += _table(["Metric", "Retrieval on", "Retrieval off"], rows)

    out += ["## Per rule", ""]
    out += _table(
        ["Rule", "Cases", "Detected (on)", "Detected (off)", "False alarms (on)", "False alarms (off)"],
        [
            [r["rule_id"], r["cases"], r["detected_retrieval_on"], r["detected_retrieval_off"],
             r["false_alarms_retrieval_on"], r["false_alarms_retrieval_off"]]
            for r in report["per_rule"]
        ],
    )
    out += ["## Per difficulty", ""]
    out += _table(
        ["Difficulty", "Cases", "Correct (on)", "Correct (off)", "Errors (on)", "Errors (off)"],
        [
            [r["difficulty"], r["cases"], _count(r["correct_retrieval_on"]),
             _count(r["correct_retrieval_off"]),
             r["errors_retrieval_on"], r["errors_retrieval_off"]]
            for r in report["per_difficulty"]
        ],
    )

    out += ["## Unclear cases (not in the main rates)", ""]
    for u in report["unclear"]:
        out += [f"**{u['case_id']}**: {u['note']}", ""]
        out += _table(
            ["Mode", "Outcome", "What the model said"],
            [[mode, u[mode]["outcome"], u[mode]["said"]] for mode in MODES],
        )
        for mode in MODES:
            for f in u[mode]["findings"]:
                out.append(
                    f"- {mode}, {f['rule_id']} lines {f['lines'][0]}-{f['lines'][1]} "
                    f"({f['confidence']}): {f['explanation']}"
                )
        out.append("")
    if not report["unclear"]:
        out += ["None.", ""]

    out += ["## Cases where the modes disagree", ""]
    if report["disagreements"]:
        for d in report["disagreements"]:
            expected = ", ".join(d["expected_rules"]) or "none (clean)"
            out.append(f"- **{d['case_id']}** (expected: {expected}) — {d['explanation']}")
        out.append("")
    else:
        out += ["None: both modes reached the same outcome with the same rules on every case.", ""]

    out += ["## All cases", ""]
    out += _table(
        ["Case", "Difficulty", "Expected", "Retrieval on", "Retrieval off"],
        [
            [c["id"], c["difficulty"], ", ".join(c["expected_rules"]) or "clean",
             c["outcome"]["retrieval_on"], c["outcome"]["retrieval_off"]]
            for c in report["cases"]
        ],
    )
    left_out = [
        f"- {c['id']}: " + ", ".join(
            f"{e['path']}:{e['start_line']}-{e['end_line']} ({e['name']}, score {e['score']})"
            for e in c["runs"]["retrieval_on"]["excluded"]
        )
        for c in report["cases"]
        if c["runs"]["retrieval_on"].get("excluded")
    ]
    if left_out:
        out += ["Chunks left out by leave-one-out (retrieval on):", *left_out, ""]
    self_hits = [
        c["id"] for c in report["cases"] if c["runs"]["retrieval_on"].get("self_retrieved")
    ]
    if self_hits:
        out += [
            "Note: with retrieval on, the index returned the case's own source lines for: "
            + ", ".join(self_hits) + ".",
            "",
        ]

    out += ["## Dropped findings", ""]
    dropped = [
        f"- {c['id']} ({mode}): {d['rule_id'] or '?'} — {d['reason']}"
        for c in report["cases"]
        for mode in MODES
        for d in c["runs"][mode]["dropped"]
    ]
    out += (dropped or ["None."]) + [""]

    errors = [
        f"- {c['id']} ({mode}): {c['runs'][mode]['error_reason']} — {c['runs'][mode]['error']}"
        for c in report["cases"]
        for mode in MODES
        if c["runs"][mode]["status"] == "error"
    ]
    out += ["## Model errors", ""] + (errors or ["None."]) + [""]

    out += ["## Limitations", ""] + [f"- {item}" for item in report["limitations"]] + [""]
    return "\n".join(out)
