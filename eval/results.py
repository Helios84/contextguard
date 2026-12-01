"""Build the results report and write it as two new dated files.

eval/results/<YYYY-MM-DD_HHMM>.json holds everything; the .md file next to
it is a human summary with tables. Files are created with mode "x", so an
existing results file is never overwritten or edited.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT
from eval.dataset import Case
from eval.metrics import (
    LINE_TOLERANCE,
    Runs,
    disagreements,
    mode_metrics,
    outcome,
    per_difficulty,
    per_rule,
    unclear_cases,
)
from eval.modes import CONTEXT

RESULTS_DIR = PROJECT_ROOT / "eval" / "results"
FORMAT_VERSION = 2
SMALL_DIFFERENCE = 2  # cases; differences up to this size are called out as weak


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


def limitations(
    cases: Sequence[Case],
    modes: Sequence[str],
    path_hint: bool,
    evidence_filter: str | None = None,
) -> list[str]:
    violation = sum(c.is_violation for c in cases)
    unclear = sum(c.is_unclear for c in cases)
    clean = len(cases) - violation - unclear
    items = [
        f"Small sample: {len(cases)} cases ({violation} violation, {clean} clean, {unclear} "
        f"unclear). One violation case moves the detection rate by about "
        f"{100 / max(violation, 1):.0f} points, so a difference of one or two cases between "
        "modes is not strong evidence.",
        "One run per case per mode, no retries. Model answers can vary between runs, so a "
        "repeat may change some outcomes.",
        "The cases, labels, rules and prompt were all written by the same team; this is a "
        "sanity check, not an independent benchmark.",
        "Labels are our judgement. Cases marked 'unclear' have a debatable label; they are "
        "reported on their own and left out of the main rates.",
        "Modes: " + "; ".join(f"{m} = {CONTEXT[m]}" for m in modes) + ". The prompt "
        "instructions are the same in every mode; only the project code shown changes.",
    ]
    if path_hint:
        items.append(
            "Every snippet starts with a comment naming its file path. This is a hint about "
            "the file's role (service, endpoint, repository); a snippet pasted in the app may "
            "not have it, and results without the hint could be worse."
        )
    else:
        items.append(
            "Path hint off: snippets were sent without their first-line path comment, so the "
            "model had to infer the file's role (service, endpoint, repository) from the code."
        )
    if "rules_only" in modes:
        items.append(
            "rules_only has no evidence block to cite, but the prompt still asks for one. The "
            "model may therefore report nothing, and any finding it does make is dropped by "
            "validation. 'Raised before validation' shows what the model noticed anyway."
        )
    if "retrieval_only" in modes:
        items.append(
            "retrieval_only has no reference examples, so any evidence a finding cites is "
            "retrieved code. Validation checks that the citation is real, not that the cited "
            "code follows the rule; the target project has legacy code that breaks its own "
            "rules. Whether the cited code shows the correct pattern needs a separate evidence "
            "audit."
        )
    if "full" in modes or "retrieval_only" in modes:
        items.append(
            "Cases read from the target clone use leave-one-out retrieval: chunks of the same "
            "file that overlap the case's lines are left out, so the model is not shown the "
            "violation itself as 'similar code'."
        )
        if evidence_filter:
            items.append(
                "Evidence quality filter: " + evidence_filter + " The signals are "
                "conservative regular expressions, so some legacy violations still get through."
            )
    items += [
        f"expected_lines are approximate; 'located' allows {LINE_TOLERANCE} lines either side.",
        "Cost is an estimate from the price basis shown, not a bill.",
    ]
    return items


def _lines_json(case: Case) -> Any:
    lines = case.expected_lines
    if lines is None:
        return None
    if isinstance(lines, dict):
        return {rule: list(r) for rule, r in lines.items()}
    return list(lines)


def build_report(
    *,
    meta: dict[str, Any],
    rule_ids: Sequence[str],
    cases: Sequence[Case],
    runs: Runs,
    price: dict[str, Any] | None,
) -> dict[str, Any]:
    modes = list(runs)
    case_rows = []
    for c in cases:
        case_rows.append(
            {
                "id": c.id,
                "set": c.set,
                "input_type": c.input_type,
                "source": c.source,
                "category": c.category,
                "difficulty": c.difficulty,
                "expected_rules": c.expected_rules,
                "expected_lines": _lines_json(c),
                "expected_path": c.expected_path,
                "file": c.file,
                "location": c.location.model_dump() if c.location else None,
                "rationale": c.rationale,
                "labelled_by": c.labelled_by,
                "outcome": {m: outcome(c, runs[m][c.id]) for m in modes},
                "runs": {m: runs[m][c.id].model_dump() for m in modes},
            }
        )
    return {
        "format_version": FORMAT_VERSION,
        **meta,
        "modes_run": modes,
        "case_count": len(cases),
        "price": price,
        "line_tolerance": LINE_TOLERANCE,
        "modes": {m: mode_metrics(cases, runs[m], price) for m in modes},
        "per_rule": per_rule(rule_ids, cases, runs),
        "per_difficulty": per_difficulty(cases, runs),
        "unclear": unclear_cases(cases, runs),
        "disagreements": disagreements(cases, runs),
        "cases": case_rows,
        "limitations": limitations(
            cases, modes, meta.get("path_hint_used", True), meta.get("evidence_filter")
        ),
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


def _of(part: int, whole: int) -> str:
    return f"{part} / {whole}"


HEADLINE: list[tuple[str, Callable[[dict[str, Any]], Any]]] = [
    ("Correct cases", lambda m: _of(m["correct"], m["cases"])),
    ("Detected (validated finding, violation cases)",
     lambda m: f"{_of(m['detected'], m['violation_cases'])} ({_pct(m['detection_rate'])})"),
    ("…and located near expected lines", lambda m: m["located"]),
    ("Raised by the model before validation (violation cases)",
     lambda m: _of(m["raised_before_validation"], m["violation_cases"])),
    ("Clean cases with no finding", lambda m: _of(m["clean_ok"], m["clean_cases"])),
    ("Clean cases where the model raised something before validation",
     lambda m: _of(m["clean_cases_raised_before_validation"], m["clean_cases"])),
    ("False alarms: findings on clean cases",
     lambda m: m["false_alarms"]["findings_on_clean_cases"]),
    ("False alarms: wrong-rule findings",
     lambda m: m["false_alarms"]["wrong_rule_findings_on_violation_cases"]),
    ('"No confident finding" results', lambda m: m["no_confident_finding"]),
    ("Model errors (never counted as correct), all calls", lambda m: m["model_errors"]),
    ("Model findings kept by validation, all calls",
     lambda m: f"{_of(m['evidence']['kept'], m['evidence']['model_findings'])} "
     f"({_pct(m['evidence']['pass_rate'])})"),
    ("Dropped for missing or invalid evidence, all calls",
     lambda m: m["evidence"]["dropped_for_evidence"]),
    ("Kept citations: reference / retrieved, all calls",
     lambda m: f"{m['evidence']['kept_citations_by_source'].get('reference', 0)} / "
     f"{m['evidence']['kept_citations_by_source'].get('retrieved', 0)}"),
    ("Tokens in / out, all calls",
     lambda m: f"{m['tokens']['input']:,} / {m['tokens']['output']:,}"),
    ("Cost estimate, all calls", lambda m: _cost(m["cost_usd"])),
    ("Model latency mean / max (ms), all calls",
     lambda m: f"{m['latency_ms']['model']['mean']} / {m['latency_ms']['model']['max']}"),
    ("Total time per case mean / max (ms), all calls",
     lambda m: f"{m['latency_ms']['total']['mean']} / {m['latency_ms']['total']['max']}"),
]


def _delta(a: int, b: int) -> str:
    return f"{a} → {b} ({b - a:+d})"


def comparison(report: dict[str, Any]) -> list[str]:
    """One factual paragraph per step from one mode to the next richer mode."""
    modes = report["modes_run"]
    out = []
    for a, b in zip(modes, modes[1:], strict=False):
        ma, mb = report["modes"][a], report["modes"][b]
        tokens_a, tokens_b = ma["tokens"]["input"], mb["tokens"]["input"]
        extra = f"{(tokens_b - tokens_a) / tokens_a * 100:+.0f}%" if tokens_a else "n/a"
        change = mb["correct"] - ma["correct"]
        size = (
            "no change"
            if change == 0
            else f"a difference of {abs(change)} case(s) out of {ma['cases']}"
            + (", too small to be strong evidence" if abs(change) <= SMALL_DIFFERENCE else "")
        )
        out += [
            f"**{a} → {b}** (from {CONTEXT[a]} to {CONTEXT[b]}):",
            f"correct {_delta(ma['correct'], mb['correct'])}; "
            f"detected {_delta(ma['detected'], mb['detected'])}; "
            f"raised before validation "
            f"{_delta(ma['raised_before_validation'], mb['raised_before_validation'])}; "
            f"false alarms {_delta(ma['false_alarms']['total'], mb['false_alarms']['total'])}; "
            f"input tokens {extra}. Overall: {size}.",
            "",
        ]
    return out


def render_markdown(report: dict[str, Any]) -> str:
    modes = report["modes_run"]
    metrics = report["modes"]
    first = metrics[modes[0]]
    index = report.get("index") or {}
    price = report.get("price")
    hashes = set(report["system_prompt_sha256"].values())
    prompt_line = (
        f"`{hashes.pop()}` (identical in all modes)"
        if len(hashes) == 1
        else ", ".join(f"{m}: `{h}`" for m, h in report["system_prompt_sha256"].items())
    )
    out = [
        f"# Evaluation: {', '.join(modes)} — {report['created_at']}",
        "",
        f"- Repository: {report['repo_label']} (`{report['repo']}`), pinned commit "
        f"`{report['pinned_commit']}`",
        f"- Model: `{report['model']}`",
        f"- System prompt SHA-256: {prompt_line}",
        f"- Index: {index.get('chunk_count', 'n/a')} chunks, built {index.get('built_at', 'n/a')}, "
        f"embedding `{(index.get('embedding') or {}).get('model', 'n/a')}`; top-k "
        f"{report['retrieval_top_k']}",
        f"- Cases: {report['case_count']} from `{report['cases_file']['path']}` "
        f"(SHA-256 `{report['cases_file']['sha256'][:12]}`)",
        f"- Price basis: {price['basis'] if price else 'unknown model price; cost not estimated'}",
        f"- Checked against {report['rules_checked']} project rules "
        f"({', '.join(report['rule_ids'])}); this is not a full code review.",
        "- Modes: " + "; ".join(f"`{m}` = {CONTEXT[m]}" for m in modes),
        f"- Path hint: {report['path_hint']}",
        f"- Leave-one-out: {report['leave_one_out']}",
        "",
        "## Headline",
        "",
        f"Quality rows use the {first['cases']} scored cases ({first['unclear_cases']} unclear "
        f"case(s) left out, see below). Rows marked 'all calls' use all {first['calls']} calls "
        "of a mode.",
        "",
    ]
    out += _table(
        ["Metric", *modes], [[label, *(get(metrics[m]) for m in modes)] for label, get in HEADLINE]
    )

    if len(modes) > 1:
        out += ["## What the differences mean", ""] + comparison(report)

    out += ["## Per rule", ""]
    out += _table(
        ["Rule", "Cases", *(f"Detected / raised ({m})" for m in modes),
         *(f"False alarms ({m})" for m in modes)],
        [
            [r["rule_id"], r["cases"],
             *(f"{r[f'detected_{m}']} / {r[f'raised_{m}']}" for m in modes),
             *(r[f"false_alarms_{m}"] for m in modes)]
            for r in report["per_rule"]
        ],
    )
    out += ["## Per difficulty", ""]
    out += _table(
        ["Difficulty", "Cases", *(f"Correct ({m})" for m in modes),
         *(f"Errors ({m})" for m in modes)],
        [
            [r["difficulty"], r["cases"], *(_count(r[f"correct_{m}"]) for m in modes),
             *(r[f"errors_{m}"] for m in modes)]
            for r in report["per_difficulty"]
        ],
    )

    out += ["## Unclear cases (not in the main rates)", ""]
    for u in report["unclear"]:
        out += [f"**{u['case_id']}**: {u['note']}", ""]
        out += _table(
            ["Mode", "Outcome", "What the model said"],
            [[m, u["modes"][m]["outcome"], u["modes"][m]["said"]] for m in modes],
        )
        for m in modes:
            for f in u["modes"][m]["findings"]:
                out.append(
                    f"- {m}, {f['rule_id']} lines {f['lines'][0]}-{f['lines'][1]} "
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
        out += ["None: all modes reached the same outcome with the same rules on every case.", ""]

    out += ["## All cases", ""]
    out += _table(
        ["Case", "Difficulty", "Expected", *modes],
        [
            [c["id"], c["difficulty"], ", ".join(c["expected_rules"]) or "clean",
             *(c["outcome"][m] for m in modes)]
            for c in report["cases"]
        ],
    )
    left_out = [
        f"- {c['id']} ({m}): " + ", ".join(
            f"{e['path']}:{e['start_line']}-{e['end_line']} ({e['name']}, score {e['score']})"
            for e in c["runs"][m]["excluded"]
        )
        for c in report["cases"]
        for m in modes
        if c["runs"][m].get("excluded")
    ]
    if left_out:
        out += ["Chunks left out by leave-one-out:", *left_out, ""]
    filtered = [
        f"- {c['id']} ({m}): " + ", ".join(
            f"{f['path']}:{f['start_line']}-{f['end_line']} (candidate {f['rank']}, "
            + ", ".join(h["rule_id"] for h in f["matches"]) + ")"
            for f in c["runs"][m]["filtered"]
        )
        for c in report["cases"]
        for m in modes
        if c["runs"][m].get("filtered")
    ]
    if filtered:
        out += ["Chunks left out by the evidence quality filter (they match a rule's "
                "violation signals):", *filtered, ""]
    self_hits = [
        f"{c['id']} ({m})" for c in report["cases"] for m in modes
        if c["runs"][m].get("self_retrieved")
    ]
    if self_hits:
        out += [
            "Note: retrieval returned the case's own source lines for: "
            + ", ".join(self_hits) + ".",
            "",
        ]

    out += ["## Dropped findings", ""]
    dropped = [
        f"- {c['id']} ({m}): {d['rule_id'] or '?'} — {d['reason']}"
        for c in report["cases"]
        for m in modes
        for d in c["runs"][m]["dropped"]
    ]
    out += (dropped or ["None."]) + [""]

    errors = [
        f"- {c['id']} ({m}): {c['runs'][m]['error_reason']} — {c['runs'][m]['error']}"
        for c in report["cases"]
        for m in modes
        if c["runs"][m]["status"] == "error"
    ]
    out += ["## Model errors", ""] + (errors or ["None."]) + [""]

    out += ["## Limitations", ""] + [f"- {item}" for item in report["limitations"]] + [""]
    return "\n".join(out)
