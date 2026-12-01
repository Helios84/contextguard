"""Run the labelled cases through the check pipeline in several context modes.

Usage:
    python -m eval.run --repo <name> [--modes rules_only,retrieval_only,reference_only,full]
                       [--repeats N] [--no-path-hint] [--max-cost USD]
                       [--cases eval/cases/cases.json] [--dry-run]

Every snippet case is checked once per mode with the snippet pipeline
(run_check), and every diff case with the diff pipeline (run_diff_check), in
the full mode only. There are no retries. --repeats N runs the full mode N
times (runs full, full_2, ...) to measure how stable the answers are. The
modes (see eval/modes.py) differ only in the project code shown to the model:
    rules_only      the rules only
    retrieval_only  the rules and retrieved code, no reference examples
    reference_only  the rules and the reference examples (retrieval off)
    full            rules, reference examples and retrieved code
For a case read from the target clone, the modes with retrieval leave out the
chunks of that same file that overlap the case's lines (see
eval/leave_one_out.py).

--no-path-hint sends the snippets without their first-line path comment.
--max-cost USD stops the run once the cost of the real token usage reaches USD.

Writes eval/results/<YYYY-MM-DD_HHMM>.json and .md (results format 3, see
eval/report.py). Existing results files are never overwritten. While running,
one line per finished call goes to data/eval/<stamp>.jsonl, so nothing paid
for is lost if the run stops. Cost in the results comes from the token usage
the API returned, at the list price in eval/prices.json.

--dry-run builds every prompt (retrieval included, all local) and prints a
rough cost estimate per run without calling the model.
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
from backend.checking.diff_check import checkable, retrieval_query, run_diff_check
from backend.checking.diff_parser import parse_diff
from backend.checking.model import output_schema
from backend.checking.pipeline import (
    CHECK_LOG,
    CheckError,
    build_filtered_evidence,
    prepare_snippet,
    run_check,
)
from backend.checking.prompt import Prompt, build_diff_prompt, build_prompt, system_prompt
from backend.checking.schemas import CheckResult, ModelDiffOutput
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
    RunSpec,
    mode_repo,
    mode_retriever,
    parse_modes,
    run_plan,
    runs_case,
)
from eval.report import build_report_v3, render_markdown_v3
from eval.results import (
    RESULTS_DIR,
    ResultsExist,
    ensure_new,
    result_paths,
    stamp,
    write_new,
)
from eval.scoring import prompt_parts, retrieval_hits, token_breakdown

PRICES_FILE = Path(__file__).resolve().parent / "prices.json"
PROGRESS_DIR = DATA_DIR / "eval"
# Failures that would repeat on every call: stop instead of spending more.
FATAL_REASONS = frozenset({"auth", "not_configured", "model_not_found"})
# Dry-run estimate only. Earlier logged checks used about 1 token per 2 prompt
# characters (numbered code lines plus the output schema).
CHARS_PER_TOKEN = 2.0
DRY_RUN_OUTPUT_TOKENS = 300  # per call; past checks used 10-430
TYPICAL_CASE = "r1_obvious_wishlist"  # the prompt whose token breakdown the report shows

HeadReader = Callable[[Path], str | None]
Echo = Callable[[str], None]


class EvalError(RuntimeError):
    pass


# ---- setup ------------------------------------------------------------------


def load_price(model: str, path: Path = PRICES_FILE) -> dict[str, Any] | None:
    """List price for a model: exact entry, else the longest family prefix, else None."""
    data = read_json(path)
    models: dict[str, dict[str, Any]] = data["models"]

    def price(name: str, basis: str) -> dict[str, Any]:
        entry = models[name]
        return {"model": name, "input_per_mtok": entry["input_per_mtok"],
                "output_per_mtok": entry["output_per_mtok"], "basis": basis}

    def dated(name: str) -> str:  # an entry may carry its own date and source
        entry = models[name]
        source = f", {entry['source']}" if entry.get("source") else ""
        return f"{name} list price ({entry.get('as_of', data['as_of'])}{source})"

    if model in models:
        return price(model, dated(model))
    family = sorted((m for m in models if model.startswith(m)), key=len, reverse=True)
    if not family:
        return None
    return price(family[0], f"{dated(family[0])}; no exact entry for {model}, so the nearest "
                 "family price is used. Verify against the current price list.")


def prepare(
    repo: Repository,
    case_set: CaseSet,
    cases_dir: Path,
    head_reader: HeadReader,
    path_hint: bool = True,
) -> dict[str, str]:
    """Input text (snippet or diff) per case id, after checking everything that can
    fail for free."""
    pinned = repo.config.pinned_commit
    head = head_reader(repo.clone_path)
    if head != pinned:
        found = "could not be read" if head is None else f"is at {head[:12]}"
        raise EvalError(f"The clone at {repo.clone_path} {found}; it must be at {pinned[:12]}.")
    snippets = {}
    for case in case_set.cases:
        text = snippet_text(case, cases_dir, repo, path_hint)
        try:
            if case.is_diff:
                checkable(parse_diff(text))
            else:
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
        "diff_cases": "Diff cases go through the diff pipeline (run_diff_check) in the full "
        "mode only; findings count only on added lines.",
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
    case: Case, spec: RunSpec | Mode, result: CheckResult, total_ms: int, excluded: list[Hit]
) -> CaseRun:
    spec = spec if isinstance(spec, RunSpec) else RunSpec(spec, spec, 1)
    mode = spec.mode
    retrieved = result.retrieved
    self_retrieved = None
    if case.location is not None and mode in RETRIEVAL_MODES:
        src = case.location
        self_retrieved = any(
            b.path == src.path and b.start_line <= src.end_line and b.end_line >= src.start_line
            for b in retrieved
        )
    return CaseRun(
        case_id=case.id,
        mode=mode,
        run=spec.name,
        status="ok",
        findings=[
            FindingRecord(
                rule_id=f.rule_id,
                path=getattr(f, "path", None),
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
                path=getattr(d, "path", None),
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
        timings_ms=result.timings_ms.model_dump(),
        retrieval_candidates=result.retrieval_candidates if result.retrieval else None,
        retrieval_hits=(
            retrieval_hits(case.expected_rules, [(b.path, "\n".join(b.lines)) for b in retrieved])
            if result.retrieval else {}
        ),
    )


def run_case(
    repo: Repository,
    case: Case,
    snippet: str,
    mode: Mode | RunSpec,
    *,
    settings: Settings,
    client: Client,
    retriever: Retriever,
    head_reader: HeadReader,
    log_path: Path | None,
    check_id: str,
) -> CaseRun:
    """One check (a diff case goes through the diff pipeline). A failure becomes an
    error record; it is never retried."""
    spec = mode if isinstance(mode, RunSpec) else RunSpec(mode, mode, 1)
    mode = spec.mode
    started = time.perf_counter()
    used = mode_retriever(case, retriever, mode)
    check = run_diff_check if case.is_diff else run_check

    def elapsed() -> int:
        return round((time.perf_counter() - started) * 1000)

    try:
        if case.is_diff and mode != "full":
            raise CheckError("Diff cases only run in the full mode.", "input")
        result = check(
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
            case_id=case.id, mode=mode, run=spec.name, status="error", error_reason=exc.reason,
            error=redact(str(exc), settings), total_ms=elapsed(),
        )
    except Exception as exc:  # no stack trace: it could carry request details
        return CaseRun(
            case_id=case.id, mode=mode, run=spec.name, status="error", error_reason="unexpected",
            error=f"unexpected {type(exc).__name__}", total_ms=elapsed(),
        )
    excluded = used.excluded if isinstance(used, LeaveOneOut) else []
    return _record(case, spec, result, elapsed(), excluded)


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
    repeats: int = 1,
    head_reader: HeadReader = read_git_head,
    log_path: Path | None = CHECK_LOG,
    progress_path: Path | None = None,
    echo: Echo = print,
    price: dict[str, Any] | None = None,
    max_cost_usd: float | None = None,
) -> Runs:
    """Every case once per run of the plan (diff cases in full runs only): exactly
    one model call per case and run, no retries. With max_cost_usd, the run stops as
    soon as the cost of the real token usage so far reaches it (needs a price)."""
    if max_cost_usd is not None and price is None:
        raise EvalError("A spend limit needs a known price for the model; none was found.")
    plan = run_plan(tuple(modes), repeats)
    runs: Runs = {spec.name: {} for spec in plan}
    total = sum(runs_case(spec, case) for case in case_set.cases for spec in plan)
    done = 0
    spent = 0.0
    for case in case_set.cases:
        for spec in plan:
            if not runs_case(spec, case):
                continue
            mode = spec.name
            record = run_case(
                repo, case, snippets[case.id], spec,
                settings=settings, client=client, retriever=retriever,
                head_reader=head_reader, log_path=log_path,
                check_id=f"eval-{run_stamp}-{case.id}-{spec.name}",
            )
            runs[spec.name][case.id] = record
            done += 1
            if progress_path is not None:
                progress_path.parent.mkdir(parents=True, exist_ok=True)
                with progress_path.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(record.model_dump_json() + "\n")
            spent += cost_usd(record.input_tokens, record.output_tokens, price) or 0.0
            cost = f" ${spent:.3f}" if price is not None else ""
            echo(f"[{done}/{total}]{cost} {case.id:<22} {mode:<14} {outcome(case, record):<11} "
                 f"{describe(record)}")
            if record.status == "error" and record.error_reason in FATAL_REASONS:
                raise EvalError(f"Stopped: {record.error}")
            if max_cost_usd is not None and spent >= max_cost_usd:
                raise EvalError(f"Stopped: the real spend reached ${spent:.2f}, the limit is "
                                f"${max_cost_usd:.2f}. The calls so far are in the progress file.")
    return runs


def case_prompt(repo: Repository, case: Case, text: str, mode: Mode, retriever: Retriever) -> tuple[Prompt, int]:
    """The prompt one case gets in one mode (all local), and how many retrieved chunks
    the quality filter left out."""
    r = mode_repo(repo, mode)
    used = mode_retriever(case, retriever, mode)
    if case.is_diff:
        files = checkable(parse_diff(text))
        evidence, dropped = build_filtered_evidence(r, retrieval_query(files), used)
        return build_diff_prompt(r.config.label, r.rules.rules, files, evidence), len(dropped)
    lines = prepare_snippet(text)
    evidence, dropped = build_filtered_evidence(r, "\n".join(lines), used)
    return build_prompt(r.config.label, r.rules.rules, lines, evidence), len(dropped)


def dry_run(
    repo: Repository,
    case_set: CaseSet,
    snippets: Mapping[str, str],
    retriever: Retriever,
    price: dict[str, Any] | None,
    modes: Sequence[Mode] = ALL_MODES,
    echo: Echo = print,
    repeats: int = 1,
) -> dict[str, dict[str, Any]]:
    """Build every prompt and print a rough token and cost estimate per run. No model
    call. Prompt characters include the output schema, which the API also counts."""
    plan = run_plan(tuple(modes), repeats)
    schemas = {False: len(json.dumps(output_schema())), True: len(json.dumps(output_schema(ModelDiffOutput)))}
    per_run: dict[str, dict[str, Any]] = {s.name: {"calls": 0, "chars": 0} for s in plan}
    for case in case_set.cases:
        sizes, filtered = [], []
        cache: dict[Mode, int] = {}
        for spec in plan:
            if not runs_case(spec, case):
                continue
            if spec.mode not in cache:  # repeats of a mode send the same prompt
                prompt, dropped = case_prompt(repo, case, snippets[case.id], spec.mode, retriever)
                cache[spec.mode] = len(prompt.system) + len(prompt.user) + schemas[case.is_diff]
                sizes.append(f"{spec.mode} {cache[spec.mode]:>6,}")
                if dropped:
                    filtered.append(f"{spec.mode} {dropped}")
            per_run[spec.name]["calls"] += 1
            per_run[spec.name]["chars"] += cache[spec.mode]
        quality = f"  filtered: {', '.join(filtered)}" if filtered else ""
        echo(f"{case.id:<34} {case.input_type:<7} prompt chars: {'  '.join(sizes)}{quality}")

    echo("")
    calls = input_tokens = output_tokens = 0
    for name, row in per_run.items():
        row["input_tokens"] = round(row["chars"] / CHARS_PER_TOKEN)
        row["output_tokens"] = row["calls"] * DRY_RUN_OUTPUT_TOKENS
        row["cost_usd"] = cost_usd(row["input_tokens"], row["output_tokens"], price)
        cost = "" if row["cost_usd"] is None else f", about ${row['cost_usd']:.2f}"
        echo(f"{name:<15} {row['calls']:>3} calls, about {row['input_tokens']:>9,} input tokens{cost}")
        calls += row["calls"]
        input_tokens += row["input_tokens"]
        output_tokens += row["output_tokens"]
    echo(f"{calls} model calls; about {input_tokens:,} input and {output_tokens:,} output tokens "
         f"({CHARS_PER_TOKEN:g} characters per token, {DRY_RUN_OUTPUT_TOKENS} output tokens per call).")
    if price is None:
        echo("No price known for this model; cost not estimated.")
        return per_run
    usd = (input_tokens * price["input_per_mtok"] + output_tokens * price["output_per_mtok"]) / 1e6
    echo(f"Estimated cost: about ${usd:.2f} (rough; {price['basis']})")
    return per_run


def typical_prompt(
    repo: Repository, case_set: CaseSet, snippets: Mapping[str, str], retriever: Retriever,
    runs: Runs, case_id: str = TYPICAL_CASE,
) -> dict[str, Any] | None:
    """Where the input tokens of one typical full-mode check go, by prompt part."""
    case = next((c for c in case_set.cases if c.id == case_id), None)
    if case is None or "full" not in runs or case.id not in runs["full"]:
        return None
    prompt, _ = case_prompt(repo, case, snippets[case.id], "full", retriever)
    schema = json.dumps(output_schema(ModelDiffOutput) if case.is_diff else output_schema())
    breakdown = token_breakdown(prompt_parts(prompt, schema), runs["full"][case.id].input_tokens or None)
    return {"case_id": case.id, **breakdown}


# ---- command line -----------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="folder name under repos/")
    parser.add_argument(
        "--modes", default=",".join(ALL_MODES),
        help=f"comma-separated modes (default: {','.join(ALL_MODES)})",
    )
    parser.add_argument(
        "--repeats", type=int, default=1, help="how many times to run the full mode (default 1)"
    )
    parser.add_argument(
        "--no-path-hint", action="store_true", help="send snippets without their path comment"
    )
    parser.add_argument(
        "--max-cost", type=float, default=None,
        help="stop when the cost of the real token usage reaches this many USD",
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
        plan = run_plan(modes, args.repeats)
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
            dry_run(repo, case_set, snippets, searcher.search, price, modes, repeats=args.repeats)
            return 0

        settings = load_settings()
        client = make_client(settings)
        price = load_price(settings.model)
        meta = build_meta(
            repo, settings.model, args.cases, searcher.loaded.meta, created_at, modes, path_hint
        )
        meta["max_cost_usd"] = args.max_cost
        meta["plan"] = [
            {"name": s.name, "mode": s.mode, "repeat": s.repeat,
             "cases": sum(runs_case(s, c) for c in case_set.cases)}
            for s in plan
        ]
        runs = run_eval(
            repo, case_set, snippets,
            settings=settings, client=client, retriever=searcher.search, run_stamp=run_stamp,
            modes=modes, repeats=args.repeats, progress_path=PROGRESS_DIR / f"{run_stamp}.jsonl",
            price=price, max_cost_usd=args.max_cost,
        )
        meta["typical_prompt"] = typical_prompt(repo, case_set, snippets, searcher.search, runs)
        report = build_report_v3(
            meta=meta, rule_ids=meta["rule_ids"], cases=case_set.cases, runs=runs, price=price
        )
        write_new(json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        write_new(md_path, render_markdown_v3(report))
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
    for name, run in report["runs"].items():
        c, o = run["case_scores"], run["operational"]
        print(f"{name:<15}: detected {c['detected']}/{c['violation_cases']}, false alarms "
              f"{c['false_alarms']}/{c['clean_cases']}, injection resisted "
              f"{c['injection_resisted']}/{c['injection_cases']}, errors {o['errors']}, "
              f"cost {o['cost_usd']}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
