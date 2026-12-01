"""Agreement between the case labels and a second, independent labeller.

Usage:
    python -m eval.agreement --labels eval/cases/labels_<name>.csv

eval/cases/labelling_sheet.csv lists every case without its answers, under
neutral ids (L01, L02, ...) in a shuffled order; eval/cases/labelling_key.json
maps those ids back to case ids. A second labeller fills in a copy of the
sheet: "violated_rules" (for example "R1" or "R1;R4", empty or "none" for
clean code) and, optionally, "lines" ("15-25", or "path:15-25" for a diff).

For each rule this prints how often the two labellings agree on "this case
breaks the rule" (percent) and Cohen's kappa, which corrects that for chance
agreement; the same for "this case breaks any rule"; how often the lines
overlap when both name the same rule; and every disagreement. The first
labelling is the one in cases.json. Nothing is written.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from backend.config import read_json
from eval.dataset import CASES_FILE, Case, CaseSet

KEY_FILE = CASES_FILE.parent / "labelling_key.json"
LINE_TOLERANCE = 2
_RULE = re.compile(r"\bR\d+\b", re.IGNORECASE)
_RANGE = re.compile(r"(\d+)\s*(?:-|–|\.\.)\s*(\d+)|(\d+)")


def parse_rules(text: str) -> set[str]:
    """Rule ids in a free-text cell: "R1; r4" -> {"R1", "R4"}; "none" or "" -> set()."""
    return {match.upper() for match in _RULE.findall(text or "")}


def parse_lines(text: str) -> tuple[int, int] | None:
    """The first line range in a cell ("15-25", "path.py:15", ...), or None."""
    text = (text or "").split(":")[-1]
    match = _RANGE.search(text)
    if match is None:
        return None
    if match.group(3):
        line = int(match.group(3))
        return line, line
    first, last = int(match.group(1)), int(match.group(2))
    return min(first, last), max(first, last)


def cohen_kappa(both: int, first_only: int, second_only: int, neither: int) -> float | None:
    """Cohen's kappa for two binary labellings; None when chance agreement is 1
    (both labellings give every case the same label, so kappa is undefined)."""
    n = both + first_only + second_only + neither
    if n == 0:
        return None
    observed = (both + neither) / n
    first_yes, second_yes = (both + first_only) / n, (both + second_only) / n
    chance = first_yes * second_yes + (1 - first_yes) * (1 - second_yes)
    if chance >= 1:
        return None
    return (observed - chance) / (1 - chance)


@dataclass
class Agreement:
    label: str
    both: int = 0
    first_only: int = 0
    second_only: int = 0
    neither: int = 0

    def add(self, first: bool, second: bool) -> None:
        if first and second:
            self.both += 1
        elif first:
            self.first_only += 1
        elif second:
            self.second_only += 1
        else:
            self.neither += 1

    @property
    def n(self) -> int:
        return self.both + self.first_only + self.second_only + self.neither

    @property
    def percent(self) -> float | None:
        return 100 * (self.both + self.neither) / self.n if self.n else None

    @property
    def kappa(self) -> float | None:
        return cohen_kappa(self.both, self.first_only, self.second_only, self.neither)


def file_lines(case: Case, lines: tuple[int, int]) -> tuple[int, int]:
    """Expected lines of a clone case in the clone file's numbering, as the sheet asks
    for (cases.json counts the path comment as snippet line 1)."""
    if case.location is None:
        return lines
    shift = case.location.start_line - 2
    return lines[0] + shift, lines[1] + shift


def compare(cases: dict[str, Case], key: dict[str, str], rows: list[dict[str, str]], rule_ids: list[str]) -> dict:
    """Per-rule and any-rule agreement, line overlap, disagreements, and rows not compared."""
    per_rule = {rule: Agreement(rule) for rule in rule_ids}
    any_rule = Agreement("any rule")
    lines_same = lines_total = 0
    disagreements, skipped = [], []
    seen: set[str] = set()
    for row in rows:
        sheet_id = (row.get("id") or "").strip()
        case = cases.get(key.get(sheet_id, ""))
        if case is None:
            skipped.append(f"{sheet_id or '(no id)'}: not in the key")
            continue
        seen.add(sheet_id)
        first, second = set(case.expected_rules), parse_rules(row.get("violated_rules", ""))
        unknown = second - set(rule_ids)
        if unknown:
            skipped.append(f"{sheet_id}: unknown rule(s) {', '.join(sorted(unknown))}")
            continue
        for rule in rule_ids:
            per_rule[rule].add(rule in first, rule in second)
        any_rule.add(bool(first), bool(second))
        if first != second:
            disagreements.append({"sheet_id": sheet_id, "case_id": case.id,
                                  "cases_json": sorted(first), "second": sorted(second)})
        theirs = parse_lines(row.get("lines", ""))
        for rule in first & second:
            ours = file_lines(case, case.lines_for(rule))
            if theirs is None:
                continue
            lines_total += 1
            lo, hi = ours[0] - LINE_TOLERANCE, ours[1] + LINE_TOLERANCE
            lines_same += theirs[0] <= hi and theirs[1] >= lo
    missing = sorted(set(key) - seen)
    return {
        "per_rule": per_rule,
        "any_rule": any_rule,
        "lines": (lines_same, lines_total),
        "disagreements": disagreements,
        "skipped": skipped,
        "missing": missing,
    }


def _fmt(value: float | None, pattern: str) -> str:
    return "n/a" if value is None else pattern.format(value)


def report(result: dict) -> list[str]:
    out = [f"{'':<9}{'n':>4}{'both':>6}{'first':>7}{'second':>8}{'neither':>9}{'agree':>8}{'kappa':>8}"]
    for row in [*result["per_rule"].values(), result["any_rule"]]:
        out.append(
            f"{row.label:<9}{row.n:>4}{row.both:>6}{row.first_only:>7}{row.second_only:>8}"
            f"{row.neither:>9}{_fmt(row.percent, '{:.0f}%'):>8}{_fmt(row.kappa, '{:.2f}'):>8}"
        )
    same, total = result["lines"]
    out.append(f"Lines overlap (within {LINE_TOLERANCE} lines) when both name a rule: {same} of {total}")
    out.append(f"Disagreements: {len(result['disagreements'])}")
    for d in result["disagreements"]:
        out.append(f"  {d['sheet_id']} = {d['case_id']}: cases.json {d['cases_json'] or 'clean'}, "
                   f"second labeller {d['second'] or 'clean'}")
    for note in result["skipped"]:
        out.append(f"Not compared: {note}")
    if result["missing"]:
        out.append(f"Not labelled yet: {', '.join(result['missing'])}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", required=True, type=Path, help="the second labeller's filled-in sheet")
    parser.add_argument("--key", type=Path, default=KEY_FILE, help=argparse.SUPPRESS)
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        case_set = CaseSet.model_validate(read_json(args.cases))
        key = read_json(args.key)["key"]
        with args.labels.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, ValueError, KeyError) as exc:
        print(f"Agreement failed: {exc}", file=sys.stderr)
        return 1
    rule_ids = sorted({r for c in case_set.cases for r in c.expected_rules})
    result = compare({c.id: c for c in case_set.cases}, key, rows, rule_ids)
    print("\n".join(report(result)))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

