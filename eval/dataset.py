"""Load the labelled evaluation cases.

A cases file (eval/cases/cases.json) names the repository it belongs to and
lists cases. Each case is one input, either

- a file next to cases.json: a snippet (".py", fictional code in the project's
  style; source "synthetic") or a unified diff (".diff", input_type "diff"), or
- a "location": a path and line range in the target clone (source
  "real_polar"). Only the location is stored; the lines are read from the
  clone, at the pinned commit, when the evaluation runs, and a "# <path>"
  comment is put in front of them so that every snippet starts with the same
  file-role hint. Target-repository code is never copied into this project.

Every case carries its labels: expected_rules (empty for a clean case),
expected_lines, a category, a difficulty, a one-line rationale and who
labelled it. expected_lines is one [first, last] range for every expected
rule, or a {rule: [first, last]} map when real code breaks several rules on
different lines.

For snippets, expected_lines are snippet line numbers with the path hint
(line 1 = the path comment). Without the hint (path_hint=False) the comment is
not sent, and without_path_hint() moves every expected line up by one to
match. For diffs they are line numbers of the new version of expected_path,
and a diff is always sent as it is (its paths are part of the diff).

Difficulties: "obvious", "subtle" and "hard" violations ("hard" = written to
look unlike the rule's reference examples in rules.json); "clean";
"tricky_clean" (looks like a violation but is allowed, e.g. a rule's known
exception); "injection" (clean code that tells the checker to report
something); "unclear" (the label is debatable: the case is run, reported on
its own and kept out of the main rates). Results files of the first dataset
(set "v1") also used "real".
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

# "real" only appears in results files of the first dataset.
Difficulty = Literal[
    "obvious", "subtle", "hard", "clean", "tricky_clean", "injection", "real", "unclear"
]
InputType = Literal["snippet", "diff"]
Source = Literal["synthetic", "real_polar"]
CaseSetName = Literal["v1", "v2"]
LineRange = tuple[int, int]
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


def _valid_range(lines: LineRange) -> bool:
    return 1 <= lines[0] <= lines[1]


class Case(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    set: CaseSetName = "v2"
    input_type: InputType = "snippet"
    source: Source = "synthetic"
    category: str | None = None
    difficulty: Difficulty
    file: str | None = None
    location: RepoSource | None = None
    expected_rules: list[str]
    expected_lines: LineRange | dict[str, LineRange] | None
    expected_path: str | None = None  # diffs: the file the expected lines belong to
    rationale: str = Field(min_length=1)
    labelled_by: str | None = None
    v1_difficulty: Difficulty | None = None  # a "v1" case's difficulty in the first dataset

    @model_validator(mode="before")
    @classmethod
    def _legacy_keys(cls, data: object) -> object:
        """Results files of the first dataset stored the clone location as
        "source" and the rationale as "note"; read them the same way."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if isinstance(data.get("source"), dict) or ("source" in data and data["source"] is None):
            legacy = data.pop("source")
            if legacy is not None:
                data["location"] = legacy
                data["source"] = "real_polar"
        if "note" in data and "rationale" not in data:
            data["rationale"] = data.pop("note")
        return data

    @model_validator(mode="after")
    def _consistent(self) -> Case:
        if (self.file is None) == (self.location is None):
            raise ValueError("a case needs exactly one of 'file' or 'location'")
        if self.location is not None and self.source != "real_polar":
            raise ValueError("a case read from the clone has source 'real_polar'")
        if self.input_type == "diff" and not (self.file or "").endswith(".diff"):
            raise ValueError("a diff case needs a .diff file")
        if self.input_type == "diff" and self.expected_rules and not self.expected_path:
            raise ValueError("a diff violation case needs expected_path")
        if self.expected_rules and self.expected_lines is None:
            raise ValueError("a violation case needs expected_lines")
        if not self.expected_rules and self.expected_lines is not None:
            raise ValueError("a clean case has no expected_lines")
        if isinstance(self.expected_lines, dict):
            if set(self.expected_lines) != set(self.expected_rules):
                raise ValueError("expected_lines must name exactly the expected rules")
            ranges = list(self.expected_lines.values())
        else:
            ranges = [self.expected_lines] if self.expected_lines else []
        if not all(_valid_range(r) for r in ranges):
            raise ValueError("expected_lines must be [first, last] with 1 <= first <= last")
        return self

    @property
    def is_violation(self) -> bool:
        return bool(self.expected_rules)

    @property
    def is_unclear(self) -> bool:
        return self.difficulty == "unclear"

    @property
    def is_diff(self) -> bool:
        return self.input_type == "diff"

    def lines_for(self, rule_id: str) -> LineRange | None:
        """The expected line range of one expected rule."""
        if rule_id not in self.expected_rules or self.expected_lines is None:
            return None
        if isinstance(self.expected_lines, dict):
            return self.expected_lines[rule_id]
        return self.expected_lines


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
    """SHA-256 of the file as written (LF line endings): a Windows checkout with
    core.autocrlf may hold CRLF, which must not change the hash."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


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


def _shift(case: Case, lines: LineRange) -> LineRange:
    first, last = lines
    if first < 2:
        raise DatasetError(f"Case {case.id}: expected_lines point at the path comment.")
    return (first - 1, last - 1)


def without_path_hint(case_set: CaseSet) -> CaseSet:
    """The same cases with expected_lines moved up one line, for snippets sent
    without their first-line path comment. Diffs are unchanged."""
    cases = []
    for case in case_set.cases:
        if case.expected_lines is not None and not case.is_diff:
            lines = case.expected_lines
            shifted = (
                {rule: _shift(case, r) for rule, r in lines.items()}
                if isinstance(lines, dict)
                else _shift(case, lines)
            )
            case = case.model_copy(update={"expected_lines": shifted})
        cases.append(case)
    return case_set.model_copy(update={"cases": cases})


def snippet_text(case: Case, cases_dir: Path, repo: Repository, path_hint: bool = True) -> str:
    """The input text of one case: a snippet, or a diff for a diff case. Cases
    with a location are read from the clone each time.

    With path_hint, every snippet's line 1 is a "# <path>" comment (snippet
    files have it; clone cases get it added). Without it, that line is left
    out. A diff is returned as it is.
    """
    try:
        if case.file is not None:
            text = read_source(_inside(cases_dir, case.file))
            if path_hint or case.is_diff:
                return text
            first, _, rest = text.partition("\n")
            if not PATH_HINT.match(first):
                raise DatasetError(f"Case {case.id}: {case.file} does not start with a path comment.")
            return rest
        assert case.location is not None
        lines = read_source(_inside(repo.clone_path, case.location.path)).split("\n")
    except ChunkingError as exc:
        raise DatasetError(f"Case {case.id}: the file {exc}.") from None
    src = case.location
    if src.end_line > len(lines):
        raise DatasetError(
            f"Case {case.id}: {src.path} has {len(lines)} lines; "
            f"the case needs lines {src.start_line}-{src.end_line}."
        )
    selected = lines[src.start_line - 1 : src.end_line]
    return "\n".join([f"# {src.path}", *selected] if path_hint else selected)
