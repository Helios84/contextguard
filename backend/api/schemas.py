"""Request bodies of the API. Unknown fields are refused."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

REPO_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
MAX_REASON_CHARS = 500
MAX_PR_NUMBER = 10_000_000


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckRequest(_Strict):
    """Exactly one of snippet, diff or pr_number."""

    repo: str = Field(pattern=REPO_NAME, description="Folder name under repos/.")
    snippet: str | None = Field(
        default=None, description="The code to check. It is only read, never run."
    )
    diff: str | None = Field(
        default=None,
        description="A unified diff (as from git diff); its added lines are checked. "
        "It is only read, never applied or run.",
    )
    pr_number: int | None = Field(
        default=None,
        ge=1,
        le=MAX_PR_NUMBER,
        description="A pull request of the repository's GitHub project: its diff is fetched "
        "(read-only) and the in-scope files are checked like a pasted diff.",
    )
    retrieval: bool = Field(default=True, description="Add similar code from the index.")

    @model_validator(mode="after")
    def _exactly_one_input(self) -> CheckRequest:
        given = [x for x in (self.snippet, self.diff, self.pr_number) if x is not None]
        if len(given) != 1:
            raise ValueError("Send exactly one of snippet, diff or pr_number.")
        return self


class DecisionRequest(_Strict):
    """Accept, dismiss (with a reason), or undo the last decision on one finding.

    The decision log is append-only: an undo is logged as its own line.
    """

    check_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    finding_index: int = Field(ge=0, description="Position of the finding in the result.")
    decision: Literal["accept", "dismiss", "undo"]
    reason: str | None = Field(default=None, max_length=MAX_REASON_CHARS)

    @model_validator(mode="after")
    def _reason_for_dismiss(self) -> DecisionRequest:
        self.reason = (self.reason or "").strip() or None
        if self.decision == "dismiss" and self.reason is None:
            raise ValueError("A reason is required to dismiss a finding.")
        return self
