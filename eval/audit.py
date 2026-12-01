"""Evidence audit: does the code a finding cites really show the rule followed?

Validation proves that a cited evidence block was in the prompt and that the
quote is in the cited lines. It cannot tell whether that code follows the
rule, and the target project has legacy code that breaks its own rules. So a
person reads every cited retrieved range in the clone and gives a verdict:

    correct   the cited lines show the rule followed
    neutral   they do not show the rule either way
    violates  they break the rule themselves

Reference examples from rules.json are curated as correct and are not audited.
Each kept finding is then graded by its citations:

    good  it cites a reference example or a retrieved range judged correct
    weak  no correct citation, and not every citation violates the rule
    bad   every citation violates the rule ("proven, but with bad evidence")

Usage:
    python -m eval.audit worksheet --results eval/results/<stamp>.json [--runs full,retrieval_only]
        writes eval/audits/<stamp>.json, one item per (rule, cited range)
        with an empty verdict, to be filled in by hand. For a results file of
        format 3 it covers the runs "full" (the first full run) and
        "retrieval_only" unless --runs names others
    python -m eval.audit summary --results eval/results/<stamp>.json
        reads the filled-in audit file and writes
        eval/results/<stamp>_audited.json and .md

Audit files hold paths, line numbers, verdicts and one-line reasons, never
target-repository code. Both commands only create new files.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.config import PROJECT_ROOT, read_json
from eval.dataset import Case, file_sha256
from eval.metrics import CaseRun, FindingRecord, describe, outcome, raised_rules
from eval.results import ResultsExist, _cost, _table, write_new

AUDITS_DIR = PROJECT_ROOT / "eval" / "audits"
FORMAT_VERSION = 1

Verdict = Literal["correct", "neutral", "violates"]
Grade = Literal["good", "weak", "bad"]
GRADE_ORDER: dict[Grade, int] = {"good": 0, "weak": 1, "bad": 2}
GRADE_LABEL: dict[Grade, str] = {
    "good": "proven with good evidence",
    "weak": "proven, evidence only neutral",
    "bad": "proven, but with bad evidence",
}

Key = tuple[str, str, int, int]  # rule id, path, first line, last line


class AuditError(RuntimeError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AuditItem(_Strict):
    rule_id: str
    path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    cited_by: list[str]  # "<case id> / <mode>"
    verdict: Verdict | None = None
    reason: str = ""

    @property
    def key(self) -> Key:
        return (self.rule_id, self.path, self.start_line, self.end_line)


class AuditFile(_Strict):
    format_version: int
    results: str  # the results file name
    results_sha256: str
    note: str
    items: list[AuditItem]
    what_this_means: list[str] = []
    runs: list[str] | None = None  # the runs the audit covers; None: every run


# ---- reading a results file -------------------------------------------------


# Case fields as results files store them; "note" is the first dataset's name
# for the rationale (Case reads both).
_CASE_FIELDS = frozenset(Case.model_fields) | {"note"}


def load_results(
    path: Path, only: list[str] | None = None
) -> tuple[dict[str, Any], list[Case], dict[str, dict[str, CaseRun]]]:
    """The report, its cases, and its runs (run name -> case id -> run), limited to the
    runs in `only` when given. A run need not hold every case."""
    report = read_json(path)
    cases: list[Case] = []
    names = [m for m in report["modes_run"] if only is None or m in only]
    runs: dict[str, dict[str, CaseRun]] = {m: {} for m in names}
    for row in report["cases"]:
        case = Case.model_validate({k: v for k, v in row.items() if k in _CASE_FIELDS})
        cases.append(case)
        for mode in names:
            if mode in row["runs"]:
                runs[mode][case.id] = CaseRun.model_validate(row["runs"][mode])
    return report, cases, runs


def default_runs(report: dict[str, Any]) -> list[str] | None:
    """Format 3: the first full run and retrieval_only; earlier formats: every run."""
    if report.get("format_version", 2) < 3:
        return None
    return [m for m in ("full", "retrieval_only") if m in report["modes_run"]]


def _key(finding: FindingRecord, path: str, start: int, end: int) -> Key:
    return (finding.rule_id, path, start, end)


def retrieved_citations(
    cases: Sequence[Case], runs: dict[str, dict[str, CaseRun]]
) -> Iterator[tuple[Case, str, FindingRecord, Key]]:
    """Every retrieved range cited by a kept finding, in any mode."""
    for case in cases:
        for mode, by_case in runs.items():
            if case.id not in by_case:
                continue
            for finding in by_case[case.id].findings:
                for e in finding.evidence:
                    if e.source == "retrieved":
                        yield case, mode, finding, _key(finding, e.path, e.start_line, e.end_line)


def worksheet(results_path: Path, only: list[str] | None = None) -> AuditFile:
    """An audit file with one empty item per distinct (rule, cited range)."""
    if only is None:
        only = default_runs(read_json(results_path))
    _, cases, runs = load_results(results_path, only)
    items: dict[Key, AuditItem] = {}
    for case, mode, _, key in retrieved_citations(cases, runs):
        item = items.get(key)
        if item is None:
            rule_id, path, start, end = key
            item = items[key] = AuditItem(
                rule_id=rule_id, path=path, start_line=start, end_line=end, cited_by=[]
            )
        label = f"{case.id} / {mode}"
        if label not in item.cited_by:
            item.cited_by.append(label)
    return AuditFile(
        format_version=FORMAT_VERSION,
        results=results_path.name,
        results_sha256=file_sha256(results_path),
        note="One item per retrieved line range cited by a kept finding. For each, read the "
        "lines in the clone at the pinned commit and set verdict to 'correct' (shows the rule "
        "followed), 'neutral' (does not show the rule) or 'violates' (breaks the rule itself), "
        "with a one-line reason. Do not paste repository code here.",
        items=list(items.values()),
        runs=list(runs) if only is not None else None,
    )


# ---- grading ------------------------------------------------------------------


def verdicts(audit: AuditFile) -> dict[Key, Verdict]:
    missing = [f"{i.rule_id} {i.path}:{i.start_line}-{i.end_line}" for i in audit.items
               if i.verdict is None or not i.reason]
    if missing:
        raise AuditError("Audit items without a verdict and reason: " + "; ".join(missing))
    return {i.key: i.verdict for i in audit.items if i.verdict is not None}


def grade_finding(finding: FindingRecord, judged: dict[Key, Verdict]) -> Grade:
    found: list[Verdict] = []
    for e in finding.evidence:
        if e.source == "reference":
            found.append("correct")
            continue
        key = _key(finding, e.path, e.start_line, e.end_line)
        if key not in judged:
            raise AuditError(f"No verdict for {key[0]} {key[1]}:{key[2]}-{key[3]}.")
        found.append(judged[key])
    if "correct" in found:
        return "good"
    if found and all(v == "violates" for v in found):
        return "bad"
    return "weak"


def case_grade(case: Case, run: CaseRun, judged: dict[Key, Verdict]) -> Grade | None:
    """For a detected violation case: the grade of its weakest expected rule, taking the
    best finding for each rule. None when the case was not detected."""
    if outcome(case, run) != "detected":
        return None
    worst: Grade = "good"
    for rule in case.expected_rules:
        grades = [grade_finding(f, judged) for f in run.findings if f.rule_id == rule]
        best = min(grades, key=GRADE_ORDER.__getitem__)
        worst = max(worst, best, key=GRADE_ORDER.__getitem__)
    return worst


def main_table(
    cases: Sequence[Case], runs: dict[str, dict[str, CaseRun]], judged: dict[Key, Verdict]
) -> dict[str, dict[str, int]]:
    """Per mode, over scored violation cases: named, proven, and proven by grade."""
    table = {}
    for mode, by_case in runs.items():
        violation = [c for c in cases if c.is_violation and not c.is_unclear and c.id in by_case]
        grades = Counter(case_grade(c, by_case[c.id], judged) for c in violation)
        table[mode] = {
            "violation_cases": len(violation),
            "named": sum(set(c.expected_rules) <= raised_rules(by_case[c.id]) for c in violation),
            "proven": sum(outcome(c, by_case[c.id]) == "detected" for c in violation),
            "proven_good": grades["good"],
            "proven_weak": grades["weak"],
            "proven_bad": grades["bad"],
        }
    return table


def audit_counts(audit: AuditFile, cases: Sequence[Case], runs: dict[str, dict[str, CaseRun]],
                 judged: dict[Key, Verdict]) -> dict[str, Any]:
    """Verdict counts per mode (one per cited range per finding) and finding grades."""
    per_mode: dict[str, Any] = {}
    for mode, by_case in runs.items():
        citations = Counter(
            judged[key] for case, m, _, key in retrieved_citations(cases, runs) if m == mode
        )
        findings = [f for c in cases if c.id in by_case for f in by_case[c.id].findings]
        uses_retrieved = [f for f in findings if any(e.source == "retrieved" for e in f.evidence)]
        per_mode[mode] = {
            "citations": {v: citations.get(v, 0) for v in ("correct", "neutral", "violates")},
            "findings_citing_retrieved": len(uses_retrieved),
            "finding_grades": dict(Counter(grade_finding(f, judged) for f in uses_retrieved)),
        }
    return {
        "distinct_ranges": len(audit.items),
        "ranges_by_verdict": dict(Counter(i.verdict for i in audit.items)),
        "per_mode": per_mode,
    }


# ---- the audited summary ------------------------------------------------------


def build_summary(results_path: Path, audit: AuditFile) -> dict[str, Any]:
    if audit.results != results_path.name or audit.results_sha256 != file_sha256(results_path):
        raise AuditError(f"The audit file is for {audit.results}, not this results file "
                         "(or the results file changed).")
    if not audit.what_this_means:
        raise AuditError("The audit file has no 'what_this_means' sentences yet.")
    report, cases, runs = load_results(results_path, audit.runs)
    judged = verdicts(audit)
    grades = {
        mode: {c.id: case_grade(c, by_case[c.id], judged)
               for c in cases if c.is_violation and c.id in by_case}
        for mode, by_case in runs.items()
    }
    if "modes" in report:  # format 2
        metrics = {m: report["modes"][m] for m in runs}
    else:  # format 3: the format-2 numbers of each run
        metrics = {m: report["runs"][m]["legacy"] for m in runs}
    keep = ("created_at", "stamp", "repo", "repo_label", "pinned_commit", "model",
            "rules_checked", "rule_ids", "system_prompt_sha256", "mode_context",
            "retrieval_top_k", "index", "cases_file", "path_hint_used", "path_hint",
            "leave_one_out", "modes_run", "case_count", "price")
    return {
        "format_version": FORMAT_VERSION,
        "results_file": {"name": results_path.name, "sha256": audit.results_sha256},
        **{k: report[k] for k in keep},
        "modes_run": list(runs),
        "audited_runs": audit.runs,
        "evidence_filter": report.get("evidence_filter"),  # absent before Stage 7
        "main_table": main_table(cases, runs, judged),
        "case_grades": grades,
        "difficulty_by_case": {c.id: c.difficulty for c in cases},
        "audit": audit.model_dump(),
        "audit_counts": audit_counts(audit, cases, runs, judged),
        "metrics": metrics,
        "per_difficulty": report["per_difficulty"],
        "unclear": report["unclear"],
        "hard_cases": [
            {"id": c.id, "expected_rules": c.expected_rules, "note": c.rationale,
             "modes": {m: {"outcome": outcome(c, runs[m][c.id]), "said": describe(runs[m][c.id]),
                           "grade": grades[m].get(c.id)} for m in runs if c.id in runs[m]}}
            for c in cases if c.difficulty == "hard"
        ],
        "what_this_means": audit.what_this_means,
    }


NO_VIOLATION = frozenset({"clean", "injection"})


def _good_by_difficulty(summary: dict[str, Any], difficulty: str, mode: str) -> int:
    of = summary["difficulty_by_case"]
    return sum(g == "good" and of[cid] == difficulty
               for cid, g in summary["case_grades"][mode].items())


def render_summary(summary: dict[str, Any]) -> str:
    modes = summary["modes_run"]
    metrics = summary["metrics"]
    index = summary.get("index") or {}
    hashes = set(summary["system_prompt_sha256"].values())
    prompt_line = (f"`{hashes.pop()}` (identical in all modes)" if len(hashes) == 1 else
                   ", ".join(f"{m}: `{h}`" for m, h in summary["system_prompt_sha256"].items()))
    price = summary.get("price")
    out = [
        f"# Does retrieval find evidence on its own? — {summary['created_at']}",
        "",
        f"- Raw results: `{summary['results_file']['name']}` (SHA-256 "
        f"`{summary['results_file']['sha256'][:12]}`); this file adds the evidence audit.",
        f"- Repository: {summary['repo_label']} (`{summary['repo']}`), pinned commit "
        f"`{summary['pinned_commit']}`",
        f"- Model: `{summary['model']}`",
        f"- System prompt SHA-256: {prompt_line}",
        f"- Index: {index.get('chunk_count', 'n/a')} chunks, built {index.get('built_at', 'n/a')}, "
        f"embedding `{(index.get('embedding') or {}).get('model', 'n/a')}`; top-k "
        f"{summary['retrieval_top_k']}",
        f"- Cases: {summary['case_count']} from `{summary['cases_file']['path']}`; one call per "
        "case per mode, no retries",
        f"- Checked against {summary['rules_checked']} project rules "
        f"({', '.join(summary['rule_ids'])}); this is not a full code review.",
        "- Modes: " + "; ".join(f"`{m}` = {summary['mode_context'][m]}" for m in modes),
        f"- Path hint: {summary['path_hint']}",
        f"- Leave-one-out: {summary['leave_one_out']}",
        f"- Evidence quality filter: {summary.get('evidence_filter') or 'off (before Stage 7)'}",
        f"- Price basis: {price['basis'] if price else 'unknown; cost not estimated'}",
        "",
        "## 1. The main question: named, proven, proven with good evidence",
        "",
        "Over the scored violation cases. *Named*: the model reported the expected rule, "
        "before validation. *Proven*: a finding for it survived validation (real rule, real "
        "lines, real quote from a block that was in the prompt). *Good evidence*: the finding "
        "cites a reference example or retrieved code that the audit judged a correct example "
        "of the rule.",
        "",
    ]
    rows = [
        ("Violations named", "named"),
        ("Violations proven (passed validation)", "proven"),
        ("…proven with good evidence", "proven_good"),
        ("…proven, evidence only neutral", "proven_weak"),
        ("…proven, but with bad evidence", "proven_bad"),
    ]
    table = summary["main_table"]
    out += _table(["", *modes], [
        [label, *(f"{table[m][key]} / {table[m]['violation_cases']}" for m in modes)]
        for label, key in rows
    ])

    out += ["## 2. False alarms", ""]
    out += _table(["", *modes], [
        ["Clean cases with a validated finding",
         *(f"{metrics[m]['clean_cases_with_findings']} / {metrics[m]['clean_cases']}"
           for m in modes)],
        ["Clean cases where the model raised something before validation",
         *(f"{metrics[m]['clean_cases_raised_before_validation']} / {metrics[m]['clean_cases']}"
           for m in modes)],
        ["Wrong-rule findings on violation cases",
         *(metrics[m]["false_alarms"]["wrong_rule_findings_on_violation_cases"] for m in modes)],
    ])
    for u in summary["unclear"]:
        out += [f"Unclear case **{u['case_id']}** (not in any rate): {u['note']}", ""]
        out += _table(["Mode", "Outcome", "What the model said"],
                      [[m, u["modes"][m]["outcome"], u["modes"][m]["said"]]
                       for m in modes if m in u["modes"]])

    out += ["## 3. Per difficulty", "",
            "Correct cases per mode. For violation groups in modes that can cite evidence, "
            "the number in brackets is how many were proven with good evidence.", ""]
    rows_d = []
    for r in summary["per_difficulty"]:
        cells = []
        for m in modes:
            correct = r[f"correct_{m}"]
            cell = "n/a" if correct is None else str(correct)
            if correct is not None and r["difficulty"] not in NO_VIOLATION and m != "rules_only":
                cell += f" ({_good_by_difficulty(summary, r['difficulty'], m)})"
            cells.append(cell)
        rows_d.append([r["difficulty"], r["cases"], *cells])
    out += _table(["Difficulty", "Cases", *modes], rows_d)

    out += ["## 4. The hard cases", ""]
    for h in summary["hard_cases"]:
        out += [f"**{h['id']}** (expected {', '.join(h['expected_rules'])}): {h['note']}", ""]
        out += _table(["Mode", "Outcome", "Evidence grade", "What the model said"], [
            [m, h["modes"][m]["outcome"], h["modes"][m]["grade"] or "—", h["modes"][m]["said"]]
            for m in modes if m in h["modes"]
        ])

    out += ["## 5. Evidence audit", "",
            "Every retrieved line range cited by a finding that passed validation, read in the "
            "clone at the pinned commit and judged by hand. Reference examples are curated and "
            "not re-judged.", ""]
    counts = summary["audit_counts"]
    audited_modes = [m for m in modes if counts["per_mode"][m]["findings_citing_retrieved"]]
    out += _table(["", *audited_modes], [
        ["Findings citing retrieved code",
         *(counts["per_mode"][m]["findings_citing_retrieved"] for m in audited_modes)],
        *([f"Citations judged '{v}'", *(counts["per_mode"][m]["citations"][v]
                                       for m in audited_modes)]
          for v in ("correct", "neutral", "violates")),
        *([f"Findings {GRADE_LABEL[g]}", *(counts["per_mode"][m]["finding_grades"].get(g, 0)
                                           for m in audited_modes)]
          for g in ("good", "weak", "bad")),
    ]) if audited_modes else ["No finding cited retrieved code.", ""]
    out += _table(["Rule", "Cited range", "Cited by", "Verdict", "Reason"], [
        [i["rule_id"], f"{i['path']}:{i['start_line']}-{i['end_line']}",
         ", ".join(i["cited_by"]), i["verdict"], i["reason"]]
        for i in summary["audit"]["items"]
    ]) if summary["audit"]["items"] else []

    out += ["## 6. Tokens, cost and latency (all calls)", ""]
    out += _table(["", *modes], [
        ["Calls", *(metrics[m]["calls"] for m in modes)],
        ["Input tokens", *(f"{metrics[m]['tokens']['input']:,}" for m in modes)],
        ["Output tokens", *(f"{metrics[m]['tokens']['output']:,}" for m in modes)],
        ["Cost estimate", *(_cost(metrics[m]["cost_usd"]) for m in modes)],
        ["Model latency mean / max (ms)",
         *(f"{metrics[m]['latency_ms']['model']['mean']} / "
           f"{metrics[m]['latency_ms']['model']['max']}" for m in modes)],
        ["Model errors", *(metrics[m]["model_errors"] for m in modes)],
    ])

    out += ["## 7. What this means", "", " ".join(summary["what_this_means"]), ""]
    return "\n".join(out)


def audited_paths(results_path: Path) -> tuple[Path, Path]:
    stem = results_path.stem
    return (results_path.with_name(f"{stem}_audited.json"),
            results_path.with_name(f"{stem}_audited.md"))


def write_summary(results_path: Path, audit_path: Path) -> tuple[Path, Path]:
    audit = AuditFile.model_validate(read_json(audit_path))
    summary = build_summary(results_path, audit)
    json_path, md_path = audited_paths(results_path)
    taken = [p.name for p in (json_path, md_path) if p.exists()]
    if taken:
        raise ResultsExist(f"{', '.join(taken)} already exist; they are never overwritten.")
    write_new(json_path, json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    write_new(md_path, render_summary(summary))
    return json_path, md_path


# ---- command line -------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["worksheet", "summary"])
    parser.add_argument("--results", type=Path, required=True, help="eval/results/<stamp>.json")
    parser.add_argument(
        "--runs", help="worksheet: comma-separated runs to audit (format 3 default: full,retrieval_only)"
    )
    parser.add_argument("--audits-dir", type=Path, default=AUDITS_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    only = [r.strip() for r in args.runs.split(",") if r.strip()] if args.runs else None
    audit_path = args.audits_dir / args.results.name
    try:
        if args.command == "worksheet":
            sheet = worksheet(args.results, only)
            write_new(audit_path, json.dumps(sheet.model_dump(), indent=2) + "\n")
            print(f"Wrote {audit_path} with {len(sheet.items)} item(s) to judge.")
        else:
            json_path, md_path = write_summary(args.results, audit_path)
            print(f"Wrote {json_path.name} and {md_path.name} in {json_path.parent}")
    except (AuditError, ResultsExist, OSError, ValueError, KeyError) as exc:
        print(f"Audit failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
