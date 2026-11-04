"""Evaluation modes: how much project context each check is given.

- rules_only: the rules alone. The reference examples are removed from the
  rules handed to the pipeline and nothing is retrieved, so the prompt holds
  no project code at all. Evidence validation is unchanged: with no evidence
  block to cite, every finding the model makes is dropped.
- reference_only: the rules and the curated reference examples from
  rules.json (the normal check with retrieval off).
- full: rules, reference examples and retrieved code (the normal check).
  Cases read from the target clone use leave-one-out retrieval.

The pipeline is not changed; a mode only changes what it is given. The
system prompt (role, principles, rules) is the same in every mode, because
the reference examples go into the user message, not into the rules text.
Normal checks and the API never use rules_only.
"""

from __future__ import annotations

from typing import Literal, get_args

from backend.config import Repository
from backend.retrieval.evidence import Retriever
from eval.dataset import Case
from eval.leave_one_out import LeaveOneOut

Mode = Literal["rules_only", "reference_only", "full"]
ALL_MODES: tuple[Mode, ...] = get_args(Mode)

CONTEXT: dict[Mode, str] = {
    "rules_only": "the rules only",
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
    return without_examples(repo) if mode == "rules_only" else repo


def mode_retriever(case: Case, retriever: Retriever, mode: Mode) -> Retriever | None:
    """The retriever for one case in one mode: None unless the mode is full."""
    if mode != "full":
        return None
    return retriever if case.source is None else LeaveOneOut(retriever, case.source)
