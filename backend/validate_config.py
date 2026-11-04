"""Read-only check of a repository's config.json and rules.json against its clone.

Usage:
    python -m backend.validate_config --repo <name>

Nothing in the clone is modified or executed; the only command run there is
`git rev-parse HEAD`. Exit code 0 means every check passed, 1 means at least
one failed.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.config import (
    REPOS_DIR,
    RULES_FILE,
    RepoConfig,
    Repository,
    Rule,
    RuleExample,
    RulesFile,
    list_repositories,
    load_config,
    read_json,
    repository_dir,
)
from backend.indexing.chunking import ChunkingError
from backend.retrieval.quality import check_references

HeadReader = Callable[[Path], str | None]


@dataclass
class Check:
    ok: bool
    message: str


@dataclass
class RuleReport:
    rule_id: str
    name: str
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


@dataclass
class Report:
    repo: str
    label: str = ""
    repo_checks: list[Check] = field(default_factory=list)
    rules: list[RuleReport] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.repo_checks) and all(r.ok for r in self.rules)


def read_git_head(clone: Path) -> str | None:
    """Current commit of a clone via `git rev-parse HEAD` (read-only), or None."""
    try:
        result = subprocess.run(
            ["git", "-C", str(clone), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def count_lines(path: Path) -> int:
    with path.open(encoding="utf-8", errors="replace") as f:
        return sum(1 for _ in f)


def _format_errors(errors: list[dict[str, Any]]) -> str:
    parts = []
    for err in errors:
        loc = ".".join(str(p) for p in err["loc"]) or "(root)"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)


def check_example(clone: Path, raw: Any) -> Check:
    """The example file exists inside the clone and its line is within the file."""
    try:
        example = RuleExample.model_validate(raw)
    except ValidationError as exc:
        return Check(False, f"example is malformed ({_format_errors(exc.errors())})")

    where = f"{example.file}:{example.line}"
    relative = Path(example.file)
    target = (clone / relative).resolve()
    if relative.is_absolute() or not target.is_relative_to(clone.resolve()):
        return Check(False, f"{where} - path must be relative to the repository root")
    if not target.is_file():
        return Check(False, f"{where} - file not found in the clone")
    total = count_lines(target)
    if example.line > total:
        return Check(False, f"{where} - line is past the end of the file ({total} lines)")
    return Check(True, f"{where} - file exists, line within {total} lines")


def check_rule(raw: Any, index: int, id_counts: Counter[str], clone: Path | None) -> RuleReport:
    data = raw if isinstance(raw, dict) else {}
    rule_id = str(data.get("id") or f"#{index + 1}")
    report = RuleReport(rule_id=rule_id, name=str(data.get("name") or "(no name)"))

    try:
        Rule.model_validate(raw)
        errors: list[dict[str, Any]] = []
    except ValidationError as exc:
        # Problems inside a single example are reported with that example below.
        errors = [e for e in exc.errors() if not (e["loc"][:1] == ("examples",) and len(e["loc"]) > 1)]
    if errors:
        report.checks.append(Check(False, f"rule is malformed ({_format_errors(errors)})"))
    else:
        report.checks.append(Check(True, "has id, name, text, source and examples"))

    if data.get("id") and id_counts[data["id"]] > 1:
        report.checks.append(Check(False, f"id {data['id']!r} is used by more than one rule"))
    elif data.get("id"):
        report.checks.append(Check(True, "id is unique"))

    examples = data.get("examples")
    if clone is None:
        report.checks.append(Check(False, "examples not checked: clone is unavailable"))
    elif isinstance(examples, list):
        report.checks.extend(check_example(clone, ex) for ex in examples)
    return report


def _reference_signals_check(config: RepoConfig, rules_file: RulesFile, clone: Path) -> Check:
    """Reference examples must not match any rule's violation signals."""
    if not any(r.violation_signals for r in rules_file.rules):
        return Check(True, "no violation signals defined")
    try:
        problems = check_references(Repository(config=config, rules=rules_file, clone_path=clone))
    except ChunkingError as exc:
        return Check(False, f"reference examples could not be checked against the signals ({exc})")
    if problems:
        return Check(False, "a violation signal is too broad: " + "; ".join(
            p.describe() for p in problems))
    return Check(True, "every reference example passes all violation signals")


def validate_repository(
    name: str,
    repos_dir: Path = REPOS_DIR,
    environ: Mapping[str, str] | None = None,
    head_reader: HeadReader = read_git_head,
) -> Report:
    report = Report(repo=name)

    try:
        config = load_config(name, repos_dir)
    except (KeyError, OSError, ValueError) as exc:
        # ValidationError and JSONDecodeError are both ValueError subclasses.
        report.repo_checks.append(Check(False, f"config.json could not be loaded: {exc}"))
        return report
    report.label = config.label
    report.repo_checks.append(Check(True, "config.json is valid"))

    # Clone and pinned commit.
    clone: Path | None = config.clone_path(environ)
    source = f" (from {config.path_env})" if config.path_env and clone != Path(config.path) else ""
    if clone.is_dir():
        report.repo_checks.append(Check(True, f"clone path exists: {clone}{source}"))
        head = head_reader(clone)
        if head is None:
            report.repo_checks.append(Check(False, "could not read the clone's commit (git rev-parse HEAD)"))
        elif head == config.pinned_commit:
            report.repo_checks.append(Check(True, f"clone is at the pinned commit {head}"))
        else:
            report.repo_checks.append(
                Check(False, f"clone is at {head}, but the pinned commit is {config.pinned_commit}")
            )
    else:
        report.repo_checks.append(Check(False, f"clone path does not exist: {clone}{source}"))
        clone = None

    # Rules file: overall schema first, then each rule on its own.
    try:
        raw = read_json(repository_dir(name, repos_dir) / RULES_FILE)
    except (OSError, ValueError) as exc:
        report.repo_checks.append(Check(False, f"rules.json could not be loaded: {exc}"))
        return report

    try:
        rules_file = RulesFile.model_validate(raw)
        report.repo_checks.append(Check(True, "rules.json is valid"))
        if rules_file.pinned_commit == config.pinned_commit:
            report.repo_checks.append(Check(True, "rules.json and config.json pin the same commit"))
        else:
            report.repo_checks.append(
                Check(False, "rules.json and config.json pin different commits")
            )
    except ValidationError as exc:
        report.repo_checks.append(
            Check(False, f"rules.json is invalid ({_format_errors(exc.errors())})")
        )
    else:
        if clone is not None:
            report.repo_checks.append(_reference_signals_check(config, rules_file, clone))

    raw_rules = raw.get("rules") if isinstance(raw, dict) else None
    if not isinstance(raw_rules, list):
        return report
    id_counts = Counter(r["id"] for r in raw_rules if isinstance(r, dict) and r.get("id"))
    report.rules = [check_rule(r, i, id_counts, clone) for i, r in enumerate(raw_rules)]
    return report


def format_report(report: Report) -> str:
    def mark(ok: bool) -> str:
        return "PASS" if ok else "FAIL"

    title = f'Config check for repository "{report.repo}"'
    lines = [title + (f" ({report.label})" if report.label else ""), "", "Repository"]
    lines += [f"  [{mark(c.ok)}] {c.message}" for c in report.repo_checks]
    if report.rules:
        lines += ["", "Rules"]
    for rule in report.rules:
        lines.append(f"  [{mark(rule.ok)}] {rule.rule_id}  {rule.name}")
        lines += [f"         [{mark(c.ok)}] {c.message}" for c in rule.checks]
    failed = sum(not r.ok for r in report.rules)
    lines += [
        "",
        f"Result: {mark(report.ok)} - {len(report.rules)} rules checked, {failed} failed",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2

    report = validate_repository(args.repo)
    print(format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
