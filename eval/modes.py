"""Evaluation modes: how much project context each check is given.

- rules_only: the rules alone. The reference examples are removed from the
  rules handed to the pipeline and nothing is retrieved, so the prompt holds
  no project code at all. Evidence validation is unchanged: with no evidence
  block to cite, every finding the model makes is dropped.
- retrieval_only: the rules (without their reference examples) and the
  retrieved code. This is how a check would look in a new repository where
  nobody has picked reference examples: any evidence must come from
  retrieval.
- reference_only: the rules and the curated reference examples from
  rules.json (the normal check with retrieval off).
- full: rules, reference examples and retrieved code (the normal check).

In both modes with retrieval, cases read from the target clone use
leave-one-out retrieval.

The pipeline is not changed; a mode only changes what it is given. The
system prompt (role, principles, rules) is the same in every mode, because
the reference examples go into the user message, not into the rules text.
Normal checks and the API never use rules_only or retrieval_only. The rules
are stripped on an in-memory copy; rules.json on disk is never changed.

A run plan lists the runs of one evaluation. The full mode (what the app runs)
can be repeated to measure stability; its runs are named full, full_2, full_3.
Diff cases only go through the full mode: the baselines compare context modes
on snippets.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

from backend.config import Repository
from backend.retrieval.evidence import Retriever
from eval.dataset import Case
from eval.leave_one_out import LeaveOneOut

Mode = Literal["rules_only", "retrieval_only", "reference_only", "full"]
ALL_MODES: tuple[Mode, ...] = get_args(Mode)
# Modes whose rules carry no reference examples, and modes that retrieve.
NO_EXAMPLE_MODES: frozenset[Mode] = frozenset({"rules_only", "retrieval_only"})
RETRIEVAL_MODES: frozenset[Mode] = frozenset({"retrieval_only", "full"})

CONTEXT: dict[Mode, str] = {
    "rules_only": "the rules only",
    "retrieval_only": "the rules and retrieved code, without the reference examples",
    "reference_only": "the rules and the reference examples from rules.json",
    "full": "the rules, the reference examples and retrieved code",
}


def parse_modes(text: str) -> tuple[Mode, ...]:
    """Comma-separated mode names, kept in the standard order."""
    names = {part.strip() for part in text.split(",") if part.strip()}
    unknown = sorted(names - set(ALL_MODES))
    if unknown or not names:
        raise ValueError(
            f"Unknown mode(s): {', '.join(unknown) or '(none given)'}. "
            f"Choose from {', '.join(ALL_MODES)}."
        )
    return tuple(m for m in ALL_MODES if m in names)


def without_examples(repo: Repository) -> Repository:
    """A copy of the repository whose rules carry no reference examples."""
    rules = [r.model_copy(update={"examples": []}) for r in repo.rules.rules]
    return repo.model_copy(update={"rules": repo.rules.model_copy(update={"rules": rules})})


def mode_repo(repo: Repository, mode: Mode) -> Repository:
    return without_examples(repo) if mode in NO_EXAMPLE_MODES else repo


def mode_retriever(case: Case, retriever: Retriever, mode: Mode) -> Retriever | None:
    """The retriever for one case in one mode: None unless the mode retrieves."""
    if mode not in RETRIEVAL_MODES:
        return None
    return retriever if case.location is None else LeaveOneOut(retriever, case.location)


@dataclass(frozen=True)
class RunSpec:
    name: str  # "full", "full_2", "rules_only", ...
    mode: Mode
    repeat: int  # 1 for the first run of a mode


def run_plan(modes: tuple[Mode, ...], repeats: int = 1) -> list[RunSpec]:
    """One run per mode, and `repeats` runs of the full mode."""
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    plan = []
    for mode in modes:
        for n in range(1, (repeats if mode == "full" else 1) + 1):
            plan.append(RunSpec(mode if n == 1 else f"{mode}_{n}", mode, n))
    return plan


def runs_case(spec: RunSpec, case: Case) -> bool:
    """Diff cases only go through the full mode."""
    return spec.mode == "full" or not case.is_diff
