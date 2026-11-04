"""Request bodies of the API. Unknown fields are refused."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

REPO_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
MAX_REASON_CHARS = 500


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckRequest(_Strict):
    repo: str = Field(pattern=REPO_NAME, description="Folder name under repos/.")
    snippet: str = Field(description="The code to check. It is only read, never run.")
    retrieval: bool = Field(default=True, description="Add similar code from the index.")


class DecisionRequest(_Strict):
    check_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    finding_index: int = Field(ge=0, description="Position of the finding in the result.")
    decision: Literal["accept", "dismiss"]
    reason: str | None = Field(default=None, max_length=MAX_REASON_CHARS)

    @model_validator(mode="after")
    def _reason_for_dismiss(self) -> DecisionRequest:
        self.reason = (self.reason or "").strip() or None
        if self.decision == "dismiss" and self.reason is None:
            raise ValueError("A reason is required to dismiss a finding.")
        return self
