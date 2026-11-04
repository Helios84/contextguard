"""Leave-one-out retrieval for cases taken from the target repository.

A case read from the clone is also in the code index, so plain retrieval
would return the very lines being checked, violation included. For such a
case the evaluation wraps the retriever: chunks from the same file whose
lines overlap the case's lines are left out, and the next-closest chunks
take their place. The pipeline itself is unchanged; it just receives a
different retriever. Normal checks and the API never use this.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.indexing.store import Hit
from backend.retrieval.evidence import Retriever
from eval.dataset import RepoSource

# Extra candidates asked for, so that k chunks remain after leaving some out.
EXTRA_CANDIDATES = 20


@dataclass
class LeaveOneOut:
    retriever: Retriever
    source: RepoSource
    excluded: list[Hit] = field(default_factory=list)

    def overlaps(self, hit: Hit) -> bool:
        c, src = hit.chunk, self.source
        return c.path == src.path and c.start_line <= src.end_line and c.end_line >= src.start_line

    def __call__(self, query: str, k: int) -> list[Hit]:
        kept: list[Hit] = []
        for hit in self.retriever(query, k + EXTRA_CANDIDATES):
            if self.overlaps(hit):
                self.excluded.append(hit)
            elif len(kept) < k:
                kept.append(hit)
        return kept
