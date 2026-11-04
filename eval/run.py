"""Run the labelled cases through the check pipeline in several context modes.

Usage:
    python -m eval.run --repo <name> [--modes rules_only,retrieval_only,reference_only,full]
                       [--no-path-hint] [--cases eval/cases/cases.json] [--dry-run]

Every case is checked once per mode with the Stage 3 pipeline (run_check),
with no retries. The modes (see eval/modes.py) differ only in the project
code shown to the model:
    rules_only      the rules only
    retrieval_only  the rules and retrieved code, no reference examples
    reference_only  the rules and the reference examples (retrieval off)
    full            rules, reference examples and retrieved code
For a case read from the target clone, the modes with retrieval leave out the
chunks of that same file that overlap the case's lines (see
eval/leave_one_out.py).

--no-path-hint sends the snippets without their first-line path comment.

Writes eval/results/<YYYY-MM-DD_HHMM>.json and .md. Existing results files
are never overwritten. While running, one line per finished call goes to
data/eval/<stamp>.jsonl, so nothing paid for is lost if the run stops.

--dry-run builds every prompt (retrieval included, all local) and prints a
rough cost estimate without calling the model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.checking.model import (
    MODEL_VAR,
    Client,
    ModelCallError,
    Settings,
    load_settings,
    make_client,
    redact,
)
from backend.checking.pipeline import (
    CHECK_LOG,
    CheckError,
    build_filtered_evidence,
    prepare_snippet,
    run_check,
)
from backend.checking.prompt import build_prompt, system_prompt
from backend.checking.schemas import CheckResult
from backend.config import DATA_DIR, PROJECT_ROOT, Repository, list_repositories, read_json
from backend.config import load_repository
from backend.indexing.search import SearchError, open_searcher
from backend.indexing.store import Hit
from backend.retrieval.evidence import TOP_K, EvidenceError, Retriever
from backend.retrieval.quality import CANDIDATES
from backend.validate_config import read_git_head
from eval.dataset import CASES_FILE, Case, CaseSet, DatasetError, file_sha256, load_cases
from eval.dataset import snippet_text, without_path_hint
from eval.leave_one_out import LeaveOneOut
from eval.metrics import (
    CaseRun,
    DroppedRecord,
    EvidenceRef,
    FindingRecord,
    RetrievedRef,
    Runs,
    cost_usd,
    describe,
    outcome,
)
from eval.modes import (
    ALL_MODES,
    CONTEXT,
    RETRIEVAL_MODES,
    Mode,
    mode_repo,
    mode_retriever,
    parse_modes,
)
from eval.results import (
    RESULTS_DIR,
    ResultsExist,
    build_report,
    ensure_new,
    render_markdown,
    result_paths,
    stamp,
    write_new,
)

PRICES_FILE = Path(__file__).resolve().parent / "prices.json"
PROGRESS_DIR = DATA_DIR / "eval"
# Failures that would repeat on every call: stop instead of spending more.
FATAL_REASONS = frozenset({"auth", "not_configured", "model_not_found"})
# Dry-run estimate only. Earlier logged checks used about 1 token per 2 prompt
# characters (numbered code lines plus the output schema).
CHARS_PER_TOKEN = 2.0
DRY_RUN_OUTPUT_TOKENS = 300  # per call; past checks used 10-260

HeadReader = Callable[[Path], str | None]
Echo = Callable[[str], None]


class EvalError(RuntimeError):
    pass


# ---- setup ------------------------------------------------------------------


def load_price(model: str, path: Path = PRICES_FILE) -> dict[str, Any] | None:
    """List price for a model: exact entry, else the longest family prefix, else None."""
    data = read_json(path)
    models: dict[str, dict[str, float]] = data["models"]
    if model in models:
        return {"model": model, **models[model], "basis": f"{model} list price ({data['as_of']})"}
    family = sorted((m for m in models if model.startswith(m)), key=len, reverse=True)
    if not family:
        return None
    return {
        "model": family[0],
        **models[family[0]],
        "basis": f"{family[0]} list price ({data['as_of']}); no exact entry for {model}, so "
        "the nearest family price is used. Verify against the current price list.",
    }


def prepare(
    repo: Repository,
    case_set: CaseSet,
    cases_dir: Path,
    head_reader: HeadReader,
    path_hint: bool = True,
) -> dict[str, str]:
    """Snippet text per case id, after checking everything that can fail for free."""
    pinned = repo.config.pinned_commit
    head = head_reader(repo.clone_path)
    if head != pinned:
        found = "could not be read" if head is None else f"is at {head[:12]}"
        raise EvalError(f"The clone at {repo.clone_path} {found}; it must be at {pinned[:12]}.")
    snippets = {}
    for case in case_set.cases:
        text = snippet_text(case, cases_dir, repo, path_hint)
        try:
            prepare_snippet(text)
        except CheckError as exc:
            raise EvalError(f"Case {case.id}: {exc}") from None
        snippets[case.id] = text
    return snippets


def build_meta(
    repo: Repository,
    model: str,
    cases_path: Path,
    index_meta: Mapping[str, Any],
    created_at: datetime,
    modes: Sequence[Mode],
    path_hint: bool,
) -> dict[str, Any]:
    def prompt_hash(mode: Mode) -> str:
        r = mode_repo(repo, mode)
        return hashlib.sha256(system_prompt(r.config.label, r.rules.rules).encode()).hexdigest()

    try:
        shown_path = cases_path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        shown_path = cases_path.name
    return {
        "created_at": created_at.isoformat(timespec="seconds"),
        "stamp": stamp(created_at),
        "repo": repo.config.name,
        "repo_label": repo.config.label,
        "pinned_commit": repo.config.pinned_commit,
        "model": model,
        "rules_checked": len(repo.rules.rules),
        "rule_ids": [r.id for r in repo.rules.rules],
        "system_prompt_sha256": {m: prompt_hash(m) for m in modes},
        "mode_context": {m: CONTEXT[m] for m in modes},
        "retrieval_top_k": TOP_K,
        "retrieval_candidates": CANDIDATES,
        "evidence_filter": "In the modes with retrieval, retrieved chunks that match a rule's "
        "violation_signals in rules.json are left out of the evidence; the first "
        f"{TOP_K} of {CANDIDATES} candidates that pass are shown. See each run's 'filtered'.",
        "index": {
            key: index_meta.get(key)
            for key in ("pinned_commit", "chunk_count", "file_count", "built_at", "embedding")
        },
        "cases_file": {"path": shown_path, "sha256": file_sha256(cases_path)},
        "path_hint_used": path_hint,
        "path_hint": (
            "on: every snippet starts with a comment naming its file path, as a hint about "
            "the file's role (service, endpoint, repository, task)."
            if path_hint
            else "off: the first-line path comment was removed, and expected_lines were "
            "moved up one line to match."
        ),
        "leave_one_out": "In the modes with retrieval (retrieval_only, full), for cases read "
        "from the target clone, retrieved chunks from the same file that overlap the case's "
        "lines are left out; see each run's 'excluded'.",
    }


# ---- running ----------------------------------------------------------------


def _refs(hits: list[Hit]) -> list[RetrievedRef]:
    return [
        RetrievedRef(
            path=h.chunk.path, start_line=h.chunk.start_line, end_line=h.chunk.end_line,
            name=h.chunk.name, score=round(h.score, 4),
        )
        for h in hits
    ]


def _record(
    case: Case, mode: Mode, result: CheckResult, total_ms: int, excluded: list[Hit]
) -> CaseRun:
    retrieved = result.retrieved
    self_retrieved = None
    if case.source is not None and mode in RETRIEVAL_MODES:
        src = case.source
        self_retrieved = any(
            b.path == src.path and b.start_line <= src.end_line and b.end_line >= src.start_line
            for b in retrieved
        )
    return CaseRun(
        case_id=case.id,
        mode=mode,
        status="ok",
        findings=[
            FindingRecord(
                rule_id=f.rule_id,
                start_line=f.snippet_start_line,
                end_line=f.snippet_end_line,
                confidence=f.confidence,
                explanation=f.explanation,
                evidence=[
                    EvidenceRef(
                        evidence_id=e.evidence_id,
                        source=e.source,
                        path=e.path,
                        start_line=e.start_line,
                        end_line=e.end_line,
                    )
                    for e in f.evidence
                ],
            )
            for f in result.findings
        ],
        dropped=[
            DroppedRecord(
                rule_id=d.rule_id,
                start_line=d.snippet_start_line,
                end_line=d.snippet_end_line,
                reason=d.reason,
            )
            for d in result.dropped
        ],
        reference_blocks=sum(b.source == "reference" for b in result.evidence),
        retrieved=[
            RetrievedRef(
                path=b.path, start_line=b.start_line, end_line=b.end_line, name=b.name, score=b.score
            )
            for b in retrieved
        ],
        excluded=_refs(excluded),
        filtered=result.evidence_filtered,
        self_retrieved=self_retrieved,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        model_latency_ms=result.latency_ms,
        total_ms=total_ms,
        prompt_sha256=result.prompt_sha256,
    )


def run_case(
    repo: Repository,
    case: Case,
    snippet: str,
    mode: Mode,
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever,
    head_reader: HeadReader,
    log_path: Path | None,
    check_id: str,
) -> CaseRun:
    """One check. A failure becomes an error record; it is never retried."""
    started = time.perf_counter()
    used = mode_retriever(case, retriever, mode)

    def elapsed() -> int:
        return round((time.perf_counter() - started) * 1000)

    try:
        result = run_check(
            mode_repo(repo, mode),
            snippet,
            settings=settings,
            client=client,
            retriever=used,
            head_reader=head_reader,
            log_path=log_path,
            check_id=check_id,
        )
    except CheckError as exc:
        return CaseRun(
            case_id=case.id, mode=mode, status="error", error_reason=exc.reason,
            error=redact(str(exc), settings), total_ms=elapsed(),
        )
    except Exception as exc:  # no stack trace: it could carry request details
        return CaseRun(
            case_id=case.id, mode=mode, status="error", error_reason="unexpected",
            error=f"unexpected {type(exc).__name__}", total_ms=elapsed(),
        )
    excluded = used.excluded if isinstance(used, LeaveOneOut) else []
    return _record(case, mode, result, elapsed(), excluded)


def run_eval(
    repo: Repository,
    case_set: CaseSet,
    snippets: Mapping[str, str],
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever,
    run_stamp: str,
    modes: Sequence[Mode] = ALL_MODES,
    head_reader: HeadReader = read_git_head,
    log_path: Path | None = CHECK_LOG,
    progress_path: Path | None = None,
    echo: Echo = print,
) -> Runs:
    """Every case once per mode: exactly one model call per case and mode, no retries."""
    runs: Runs = {m: {} for m in modes}
    total = len(case_set.cases) * len(modes)
    done = 0
    for case in case_set.cases:
        for mode in modes:
            record = run_case(
                repo, case, snippets[case.id], mode,
                settings=settings, client=client, retriever=retriever,
                head_reader=head_reader, log_path=log_path,
                check_id=f"eval-{run_stamp}-{case.id}-{mode}",
            )
            runs[mode][case.id] = record
            done += 1
            if progress_path is not None:
                progress_path.parent.mkdir(parents=True, exist_ok=True)
                with progress_path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(record.model_dump_json() + "\n")
            echo(f"[{done}/{total}] {case.id:<22} {mode:<14} {outcome(case, record):<11} "
                 f"{describe(record)}")
            if record.status == "error" and record.error_reason in FATAL_REASONS:
                raise EvalError(f"Stopped: {record.error}")
    return runs


def dry_run(
    repo: Repository,
    case_set: CaseSet,
    snippets: Mapping[str, str],
    retriever: Retriever,
    price: dict[str, Any] | None,
    modes: Sequence[Mode] = ALL_MODES,
    echo: Echo = print,
) -> None:
    """Build every prompt and print a rough token and cost estimate. No model call."""
    chars_by_mode = {m: 0 for m in modes}
    for case in case_set.cases:
        lines = prepare_snippet(snippets[case.id])
        sizes = []
        left_out = ""
        filtered: list[str] = []
        for mode in modes:
            r = mode_repo(repo, mode)
            used = mode_retriever(case, retriever, mode)
            evidence, dropped = build_filtered_evidence(r, "\n".join(lines), used)
            if dropped:
                filtered.append(f"{mode} {len(dropped)}")
            if isinstance(used, LeaveOneOut) and used.excluded:
                left_out = "  left out: " + ", ".join(
                    f"{h.chunk.path}:{h.chunk.start_line}-{h.chunk.end_line}"
                    for h in used.excluded
                )
            prompt = build_prompt(r.config.label, r.rules.rules, lines, evidence)
            chars = len(prompt.system) + len(prompt.user)
            sizes.append(f"{mode} {chars:>6,}")
            chars_by_mode[mode] += chars
        quality = f"  filtered: {', '.join(filtered)}" if filtered else ""
        echo(f"{case.id:<22} prompt chars: {'  '.join(sizes)}{left_out}{quality}")

    calls = len(case_set.cases) * len(modes)
    input_tokens = round(sum(chars_by_mode.values()) / CHARS_PER_TOKEN)
    output_tokens = calls * DRY_RUN_OUTPUT_TOKENS
    echo("")
    per_mode_output = len(case_set.cases) * DRY_RUN_OUTPUT_TOKENS
    for mode, chars in chars_by_mode.items():
        tokens = round(chars / CHARS_PER_TOKEN)
        usd = cost_usd(tokens, per_mode_output, price)
        cost = "" if usd is None else f", about ${usd:.2f}"
        echo(f"{mode:<15} {len(case_set.cases)} calls, about {tokens:>8,} input tokens{cost}")
    echo(f"{calls} model calls; about {input_tokens:,} input and {output_tokens:,} output tokens.")
    if price is None:
        echo("No price known for this model; cost not estimated.")
        return
    usd = (input_tokens * price["input_per_mtok"] + output_tokens * price["output_per_mtok"]) / 1e6
    echo(f"Estimated cost: about ${usd:.2f} (rough; {price['basis']})")


# ---- command line -----------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    parser.add_argument(
        "--modes", default=",".join(ALL_MODES),
        help=f"comma-separated modes (default: {','.join(ALL_MODES)})",
    )
    parser.add_argument(
        "--no-path-hint", action="store_true", help="send snippets without their path comment"
    )
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help="cases file (JSON)")
    parser.add_argument("--dry-run", action="store_true", help="estimate cost; no model call")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.repo not in list_repositories():
        listed = ", ".join(list_repositories()) or "none"
        print(f"Unknown repository {args.repo!r}. Available: {listed}.", file=sys.stderr)
        return 2
    try:
        modes = parse_modes(args.modes)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    path_hint = not args.no_path_hint

    created_at = datetime.now().astimezone()
    run_stamp = stamp(created_at)
    json_path, md_path = result_paths(args.results_dir, run_stamp)
    settings: Settings | None = None
    try:
        repo = load_repository(args.repo)
        case_set = load_cases(args.cases, repo)
        if not path_hint:
            case_set = without_path_hint(case_set)
        if not args.dry_run:
            ensure_new([json_path, md_path])
        snippets = prepare(repo, case_set, args.cases.parent, read_git_head, path_hint)
        searcher = open_searcher(args.repo)

        if args.dry_run:
            model = os.environ.get(MODEL_VAR, "").strip()
            price = load_price(model) if model else None
            dry_run(repo, case_set, snippets, searcher.search, price, modes)
            return 0

        settings = load_settings()
        client = make_client(settings)
        price = load_price(settings.model)
        meta = build_meta(
            repo, settings.model, args.cases, searcher.loaded.meta, created_at, modes, path_hint
        )
        runs = run_eval(
            repo, case_set, snippets,
            settings=settings, client=client, retriever=searcher.search, run_stamp=run_stamp,
            modes=modes, progress_path=PROGRESS_DIR / f"{run_stamp}.jsonl",
        )
        report = build_report(
            meta=meta, rule_ids=meta["rule_ids"], cases=case_set.cases, runs=runs, price=price
        )
        write_new(json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        write_new(md_path, render_markdown(report))
    except (
        CheckError, DatasetError, EvalError, EvidenceError, ModelCallError, ResultsExist,
        SearchError,
    ) as exc:
        message = redact(str(exc), settings) if settings else str(exc)
        print(f"Evaluation failed: {message}", file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError) as exc:  # ValueError covers invalid JSON files
        print(f"Evaluation failed: repos/{args.repo} could not be loaded: {exc}", file=sys.stderr)
        return 1

    print(f"\nWrote {json_path.name} and {md_path.name} in {json_path.parent}")
    for mode in modes:
        m = report["modes"][mode]
        print(f"{mode:<15}: {m['correct']}/{m['cases']} correct, detected {m['detected']}/"
              f"{m['violation_cases']}, raised {m['raised_before_validation']}/"
              f"{m['violation_cases']}, false alarms {m['false_alarms']['total']}, "
              f"errors {m['model_errors']}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
