"""Wall-clock time of each step of one check, in whole milliseconds.

The steps are the fixed pipeline steps (see pipeline.py), in the order they
run:

    input       input checks (size, encoding, diff parsing) and the
                pinned-commit check of the clone
    retrieval   the similarity search for retrieval candidates
    filter      the evidence quality filter over those candidates
    references  reading the reference examples from rules.json
    prompt      building the prompt and checking its size
    model       the one model call
    validation  validating the model's findings ("evidence or silence")
    total       from the start of the check to its result

A step that did not run (retrieval and filter when retrieval is off, or
everything after a failed model call) stays 0. Times are measured with
time.perf_counter and hold no input text.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter

STEPS = ("input", "retrieval", "filter", "references", "prompt", "model", "validation")


class StepTimer:
    """Adds up the time spent in each named step; one timer per check."""

    def __init__(self) -> None:
        self._started = perf_counter()
        self._seconds: dict[str, float] = dict.fromkeys(STEPS, 0.0)

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        if name not in self._seconds:
            raise ValueError(f"Unknown step {name!r}; expected one of {', '.join(STEPS)}.")
        start = perf_counter()
        try:
            yield
        finally:
            self._seconds[name] += perf_counter() - start

    def as_dict(self) -> dict[str, int]:
        """Every step in milliseconds, plus "total" up to now."""
        ms = {name: round(seconds * 1000) for name, seconds in self._seconds.items()}
        ms["total"] = round((perf_counter() - self._started) * 1000)
        return ms
