"""Load the labelled evaluation cases.

A cases file (eval/cases/cases.json) names the repository it belongs to and
lists cases. Each case is either

- a snippet file next to cases.json (fictional code in the project's style), or
- a "source": a path and line range in the target clone. Only the location is
  stored; the lines are read from the clone, at the pinned commit, when the
  evaluation runs, and a "# <path>" comment is put in front of them so that
  every snippet starts with the same file-role hint. Target-repository code is
  never copied into this project.

expected_lines are snippet line numbers with the path hint (line 1 = the path
comment). Without the hint (path_hint=False) the comment is not sent, and
without_path_hint() moves every expected line up by one to match.
Difficulty "unclear" marks a case whose label is debatable; it is reported on
its own and kept out of the main rates. Difficulty "hard" marks a violation
written to look unlike the rule's reference examples in rules.json.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.config import PROJECT_ROOT, Repository, read_json
from backend.indexing.chunking import ChunkingError, read_source

CASES_FILE = PROJECT_ROOT / "eval" / "cases" / "cases.json"

Difficulty = Literal["obvious", "subtle", "hard", "clean", "injection", "real", "unclear"]
PATH_HINT = re.compile(r"^# \S+\.py$")  # the first line of every snippet file


class DatasetError(RuntimeError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RepoSource(_Strict):
    """A line range in the target clone; the code itself is never stored."""

    path: str = Field(min_length=1, description="Relative to the repository root.")
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> RepoSource:
        if self.end_line < self.start_line:
            raise ValueError("end_line is before start_line")
        return self


class Case(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    file: str | None = None
    source: RepoSource | None = None
    expected_rules: list[str]
    expected_lines: tuple[int, int] | None
    difficulty: Difficulty
    note: str = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Case:
        if (self.file is None) == (self.source is None):
            raise ValueError("a case needs exactly one of 'file' or 'source'")
        if self.expected_rules and self.expected_lines is None:
            raise ValueError("a violation case needs expected_lines")
        if not self.expected_rules and self.expected_lines is not None:
            raise ValueError("a clean case has no expected_lines")
        if self.expected_lines and not 1 <= self.expected_lines[0] <= self.expected_lines[1]:
            raise ValueError("expected_lines must be [first, last] with 1 <= first <= last")
        return self

    @property
    def is_violation(self) -> bool:
        return bool(self.expected_rules)

    @property
    def is_unclear(self) -> bool:
        return self.difficulty == "unclear"


class CaseSet(_Strict):
    repo: str = Field(min_length=1)
    note: str | None = None
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> CaseSet:
        ids = [c.id for c in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case ids must be unique")
        return self


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_cases(path: Path, repo: Repository) -> CaseSet:
    """Read and check a cases file against the repository's name and rules."""
    try:
        case_set = CaseSet.model_validate(read_json(path))
    except (OSError, ValueError) as exc:  # pydantic's ValidationError is a ValueError
        raise DatasetError(f"{path} could not be loaded: {exc}") from None
    if case_set.repo != repo.config.name:
        raise DatasetError(
            f"{path} is for repository {case_set.repo!r}, not {repo.config.name!r}."
        )
    rule_ids = {r.id for r in repo.rules.rules}
    for case in case_set.cases:
        unknown = [r for r in case.expected_rules if r not in rule_ids]
        if unknown:
            raise DatasetError(f"Case {case.id} expects unknown rule(s): {', '.join(unknown)}.")
    return case_set


def _inside(base: Path, relative: str) -> Path:
    rel = Path(relative)
    target = (base / rel).resolve()
    if rel.is_absolute() or not target.is_relative_to(base.resolve()):
        raise DatasetError(f"{relative!r} must be a relative path inside {base}.")
    if not target.is_file():
        raise DatasetError(f"{relative} was not found in {base}.")
    return target


def without_path_hint(case_set: CaseSet) -> CaseSet:
    """The same cases with expected_lines moved up one line, for snippets sent
    without their first-line path comment."""
    cases = []
    for case in case_set.cases:
        if case.expected_lines is not None:
            first, last = case.expected_lines
            if first < 2:
                raise DatasetError(f"Case {case.id}: expected_lines point at the path comment.")
            case = case.model_copy(update={"expected_lines": (first - 1, last - 1)})
        cases.append(case)
    return case_set.model_copy(update={"cases": cases})


def snippet_text(case: Case, cases_dir: Path, repo: Repository, path_hint: bool = True) -> str:
    """The snippet for one case. Source cases are read from the clone each time.

    With path_hint, every snippet's line 1 is a "# <path>" comment (snippet
    files have it; source cases get it added). Without it, that line is left out.
    """
    try:
        if case.file is not None:
            text = read_source(_inside(cases_dir, case.file))
            if path_hint:
                return text
            first, _, rest = text.partition("\n")
            if not PATH_HINT.match(first):
                raise DatasetError(f"Case {case.id}: {case.file} does not start with a path comment.")
            return rest
        assert case.source is not None
        lines = read_source(_inside(repo.clone_path, case.source.path)).split("\n")
    except ChunkingError as exc:
        raise DatasetError(f"Case {case.id}: the file {exc}.") from None
    src = case.source
    if src.end_line > len(lines):
        raise DatasetError(
            f"Case {case.id}: {src.path} has {len(lines)} lines; "
            f"the case needs lines {src.start_line}-{src.end_line}."
        )
    selected = lines[src.start_line - 1 : src.end_line]
    return "\n".join([f"# {src.path}", *selected] if path_hint else selected)
