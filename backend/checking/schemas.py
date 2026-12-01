"""Data shapes for one check: what the model must return and what we report.

ModelOutput is the JSON schema the model is constrained to. Everything the
model returns is still re-validated here and then checked against the
prompt in validation.py ("evidence or silence"); nothing is trusted as-is.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Confidence = Literal["low", "medium", "high"]
EvidenceSource = Literal["reference", "retrieved"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- What the model returns -------------------------------------------------


class ModelEvidence(_Strict):
    evidence_id: str = Field(description="Id of a provided evidence block, e.g. E2.")
    start_line: int = Field(ge=1, description="First cited line, as numbered in that block.")
    end_line: int = Field(ge=1, description="Last cited line, as numbered in that block.")
    quote: str = Field(
        min_length=1,
        max_length=8000,
        description="Exact text copied from those lines, without line numbers.",
    )


class ModelFinding(_Strict):
    rule_id: str = Field(description="Id of the broken rule, e.g. R1.")
    snippet_start_line: int = Field(ge=1)
    snippet_end_line: int = Field(ge=1)
    snippet_quote: str = Field(
        min_length=1,
        max_length=8000,
        description="Exact text copied from those snippet lines, without line numbers.",
    )
    explanation: str = Field(
        min_length=1, description="Plain English, 1-3 sentences: what breaks the rule."
    )
    evidence: list[ModelEvidence] = Field(
        description="Project code showing the rule followed correctly."
    )
    confidence: Confidence


class ModelOutput(_Strict):
    findings: list[ModelFinding]


class ModelDiffFinding(ModelFinding):
    """A finding on a diff: line numbers are those of the file's new version."""

    path: str = Field(description="Path of the changed file, copied exactly from the diff.")


class ModelDiffOutput(_Strict):
    findings: list[ModelDiffFinding]


# ---- Evidence given to the model -------------------------------------------


class EvidenceBlock(_Strict):
    """A numbered piece of repository code shown to the model."""

    evidence_id: str
    source: EvidenceSource
    path: str  # relative to the repository root
    start_line: int
    end_line: int
    lines: list[str]  # lines[0] is start_line
    rule_ids: list[str] = Field(default_factory=list)  # reference blocks only
    name: str | None = None  # retrieved chunks: function or class name
    kind: str | None = None
    rank: int | None = None  # retrieved chunks: 1 = closest
    score: float | None = None
    note: str | None = None  # e.g. "first 80 of 140 lines"


class SignalHit(_Strict):
    rule_id: str
    line: int  # first matching line, in repository numbering


class FilteredChunk(_Strict):
    """A retrieved chunk left out of the evidence: it matches a rule's violation signals."""

    path: str
    start_line: int
    end_line: int
    name: str
    kind: str
    rank: int  # among the retrieval candidates, 1 = closest
    score: float
    matches: list[SignalHit]

    @property
    def rule_ids(self) -> list[str]:
        return [m.rule_id for m in self.matches]


# ---- What one check reports -------------------------------------------------


class ReportedEvidence(_Strict):
    evidence_id: str
    source: EvidenceSource
    path: str
    start_line: int
    end_line: int
    quote: str


class ReportedFinding(_Strict):
    rule_id: str
    rule_name: str
    snippet_start_line: int
    snippet_end_line: int
    snippet_quote: str
    explanation: str
    evidence: list[ReportedEvidence]
    confidence: Confidence


class DroppedFinding(_Strict):
    rule_id: str | None
    snippet_start_line: int | None
    snippet_end_line: int | None
    reason: str


class Usage(_Strict):
    input_tokens: int = 0
    output_tokens: int = 0


class Timings(_Strict):
    """Milliseconds per pipeline step (see timing.py); 0 for a step that did not run."""

    input: int = 0
    retrieval: int = 0
    filter: int = 0
    references: int = 0
    prompt: int = 0
    model: int = 0
    validation: int = 0
    total: int = 0


class CheckResult(_Strict):
    repo: str
    repo_label: str
    repo_url: str | None = None  # from config.json, for links to the pinned commit
    pinned_commit: str
    model: str
    retrieval: bool
    rules_checked: int
    rule_ids: list[str]
    snippet_lines: int
    findings: list[ReportedFinding]
    dropped: list[DroppedFinding]
    evidence: list[EvidenceBlock]
    # Retrieved candidates left out by the quality filter: never shown to the model.
    evidence_filtered: list[FilteredChunk] = Field(default_factory=list)
    retrieval_candidates: int = 0  # hits the search returned before the filter; 0 without retrieval
    prompt_sha256: str
    latency_ms: int  # the model call only; timings_ms.total is the whole check
    usage: Usage
    timings_ms: Timings = Field(default_factory=Timings)

    @property
    def retrieved(self) -> list[EvidenceBlock]:
        return [b for b in self.evidence if b.source == "retrieved"]


# ---- What a diff check reports ----------------------------------------------
# Line numbers (snippet_start_line, snippet_end_line, DiffLineOut.number) are
# those of the new version of the file named by `path`.


class ReportedDiffFinding(ReportedFinding):
    path: str


class DroppedDiffFinding(DroppedFinding):
    path: str | None


class DiffLineOut(_Strict):
    number: int
    text: str
    added: bool


class DiffHunkOut(_Strict):
    start_line: int
    end_line: int
    lines: list[DiffLineOut]


class DiffFileOut(_Strict):
    path: str
    old_path: str | None  # set for a renamed file
    status: Literal["modified", "added", "renamed"]
    added_lines: int
    hunks: list[DiffHunkOut]


class SkippedDiffFile(_Strict):
    path: str
    reason: str


class DiffCheckResult(CheckResult):
    """A diff check: findings name their file; snippet_lines counts all shown lines."""

    input: Literal["diff"] = "diff"
    findings: list[ReportedDiffFinding]
    dropped: list[DroppedDiffFinding]
    files: list[DiffFileOut]
    skipped: list[SkippedDiffFile]
