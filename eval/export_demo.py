"""Export the demo data of the web app's mock mode from a real evaluation run.

Usage:
    python -m eval.export_demo --results eval/results/<stamp>.json
                               [--cases r1_obvious,r4_obvious,clean_service,diff_added_r1]

Mock mode (the Vercel site, and the app without VITE_BACKEND_MODE=live) shows
the real setup and replays real saved outputs; it never invents a finding.
This command writes web/src/data/demo.json with:

- the repository, its config and the 5 rules, as the API reports them;
- one sample per case: the case's input as it was sent (no path hint), and
  the answer the live system gave for it in the first full-mode run of the
  results file: findings, dropped findings, evidence paths and lines,
  timings, token usage.

The evidence blocks are rebuilt locally (retrieval included) and the prompt is
compared with the prompt_sha256 the run recorded; the export stops if they
differ, so the blocks listed are exactly the ones the model saw. Target
repository code is never written: blocks keep their path and line range only
(the page links them to GitHub at the pinned commit). Fields the results file
does not hold are listed in "missing_fields" and left null, never filled in.

Needs the target clone at the pinned commit and the built index (both local).
No model call and no network access.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from backend.api.app import _rule_json
from backend.checking.diff_check import checkable, retrieval_query
from backend.checking.diff_parser import parse_diff
from backend.checking.pipeline import MAX_SNIPPET_BYTES, MAX_SNIPPET_LINES, build_filtered_evidence, prepare_snippet
from backend.checking.prompt import build_diff_prompt, build_prompt
from backend.config import PROJECT_ROOT, Repository, load_repository, read_json
from backend.indexing.search import open_searcher
from eval.dataset import CASES_FILE, Case, load_cases, snippet_text
from eval.modes import mode_retriever

WEB_DATA_DIR = PROJECT_ROOT / "web" / "src" / "data"
DEMO_FILE = "demo.json"
FORMAT_VERSION = 1
RUN = "full"  # the first run of the mode the app uses
DEFAULT_CASES = ("r1_obvious", "r4_obvious", "clean_service", "diff_added_r1")
MISSING_FIELDS = [
    "findings[].snippet_quote: the quote the model gave is not kept in results files",
    "findings[].evidence[].quote: as above",
    "evidence[].lines: target repository code is never stored in this repository; open the "
    "path on GitHub at the pinned commit",
    "check_id: demo checks have no backend id; Accept and Dismiss stay in the browser",
]
TITLES = {  # short sample names for the picker; the case id is shown next to them
    "r1_obvious": "Service runs its own query",
    "r4_obvious": "Ids passed instead of objects",
    "clean_service": "Service that follows the rules",
    "diff_added_r1": "Diff: new service method runs a query",
}


class ExportError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.name


def _block(block: Any) -> dict[str, Any]:
    """An evidence block as the API sends it, without its code."""
    return {
        "evidence_id": block.evidence_id,
        "source": block.source,
        "path": block.path,
        "start_line": block.start_line,
        "end_line": block.end_line,
        "lines": None,
        "rule_ids": list(block.rule_ids),
        "name": block.name,
        "kind": block.kind,
        "rank": block.rank,
        "score": block.score,
        "note": block.note,
    }


def _files(files: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "path": f.path, "old_path": f.old_path, "status": f.status, "added_lines": f.added_count,
            "hunks": [
                {"start_line": h.start_line, "end_line": h.end_line,
                 "lines": [{"number": x.number, "text": x.text, "added": x.added} for x in h.lines]}
                for h in f.hunks
            ],
        }
        for f in files
    ]


def rebuild(repo: Repository, case: Case, text: str, retriever: Any) -> tuple[list[Any], str, dict[str, Any]]:
    """The evidence blocks and prompt hash of the case's full-mode check, and the
    input-side fields (snippet_lines, and files for a diff)."""
    used = mode_retriever(case, retriever, RUN)
    rules = repo.rules.rules
    if case.is_diff:
        parsed = parse_diff(text)
        files = checkable(parsed)
        blocks, _ = build_filtered_evidence(repo, retrieval_query(files), used)
        prompt = build_diff_prompt(repo.config.label, rules, files, blocks)
        extra = {
            "input": "diff",
            "snippet_lines": sum(len(f.lines) for f in files),
            "files": _files(files),
            "skipped": [{"path": s.path, "reason": s.reason} for s in parsed.skipped],
        }
    else:
        lines = prepare_snippet(text)
        blocks, _ = build_filtered_evidence(repo, "\n".join(lines), used)
        prompt = build_prompt(repo.config.label, rules, lines, blocks)
        extra = {"snippet_lines": len(lines)}
    return blocks, prompt.sha256, extra


def sample(repo: Repository, case: Case, text: str, row: dict[str, Any], report: dict[str, Any],
           retriever: Any) -> dict[str, Any]:
    run = row["runs"].get(RUN)
    if run is None or run["status"] != "ok":
        raise ExportError(f"Case {case.id} has no successful {RUN!r} run in the results file.")
    blocks, sha, extra = rebuild(repo, case, text, retriever)
    if sha != run["prompt_sha256"]:
        raise ExportError(
            f"Case {case.id}: the rebuilt prompt differs from the one the run sent (SHA-256 "
            f"{sha[:12]} vs {run['prompt_sha256'][:12]}). Is the clone at the pinned commit and "
            "the index the one the run used?"
        )
    by_id = {b.evidence_id: b for b in blocks}
    names = {r.id: r.name for r in repo.rules.rules}
    findings = []
    for f in run["findings"]:
        finding = {
            "rule_id": f["rule_id"],
            "rule_name": names.get(f["rule_id"], f["rule_id"]),
            "snippet_start_line": f["start_line"],
            "snippet_end_line": f["end_line"],
            "snippet_quote": None,
            "explanation": f["explanation"],
            "confidence": f["confidence"],
            "evidence": [
                {"evidence_id": e["evidence_id"], "source": e["source"], "path": e["path"],
                 "start_line": e["start_line"], "end_line": e["end_line"], "quote": None,
                 "block": {"path": by_id[e["evidence_id"]].path,
                           "start_line": by_id[e["evidence_id"]].start_line,
                           "end_line": by_id[e["evidence_id"]].end_line, "lines": None}}
                for e in f["evidence"]
            ],
        }
        if f.get("path"):
            finding["path"] = f["path"]
        findings.append(finding)
    dropped = [
        {"rule_id": d["rule_id"], "snippet_start_line": d["start_line"], "snippet_end_line": d["end_line"],
         "reason": d["reason"], **({"path": d["path"]} if case.is_diff else {})}
        for d in run["dropped"]
    ]
    result = {
        "check_id": None,
        "backend_session": None,
        "repo": repo.config.name,
        "repo_label": repo.config.label,
        "repo_url": repo.config.url,
        "pinned_commit": repo.config.pinned_commit,
        "model": report["model"],
        "retrieval": True,
        "rules_checked": len(repo.rules.rules),
        "rule_ids": [r.id for r in repo.rules.rules],
        **extra,
        "findings": findings,
        "dropped": dropped,
        "evidence": [_block(b) for b in blocks],
        "evidence_filtered": run["filtered"],
        "retrieval_candidates": run["retrieval_candidates"],
        "prompt_sha256": run["prompt_sha256"],
        "latency_ms": run["model_latency_ms"],
        "usage": {"input_tokens": run["input_tokens"], "output_tokens": run["output_tokens"]},
        "timings_ms": run["timings_ms"],
    }
    return {
        "id": case.id,
        "input_type": "diff" if case.is_diff else "snippet",
        "tag": ", ".join(case.expected_rules) or "Clean",
        "title": TITLES.get(case.id, case.id),
        "case_id": case.id,
        "code": text,
        "result": result,
    }


def build_demo(results_path: Path, case_ids: list[str], cases_path: Path = CASES_FILE) -> dict[str, Any]:
    report = read_json(results_path)
    if report.get("format_version") != 3:
        raise ExportError(f"{results_path.name} is not a results file of format 3.")
    if report.get("path_hint_used"):
        raise ExportError("The demo needs a run without the path hint, as the app sends snippets.")
    repo = load_repository(report["repo"])
    if repo.config.pinned_commit != report["pinned_commit"]:
        raise ExportError("The repository is pinned to another commit than the results file.")
    case_set = load_cases(cases_path, repo)
    cases = {c.id: c for c in case_set.cases}
    rows = {row["id"]: row for row in report["cases"]}
    searcher = open_searcher(repo.config.name)
    samples = []
    for case_id in case_ids:
        if case_id not in cases or case_id not in rows:
            raise ExportError(f"Case {case_id} is not in both the cases file and the results file.")
        case = cases[case_id]
        text = snippet_text(case, cases_path.parent, repo, path_hint=False)
        samples.append(sample(repo, case, text, rows[case_id], report, searcher.search))
    config = repo.config
    loaded = repo.rules
    return {
        "format_version": FORMAT_VERSION,
        "note": "Real saved outputs of the live system, replayed in mock mode. Nothing here was "
                "invented: see source and missing_fields.",
        "source": {
            "results": _display(results_path),
            "results_sha256": _sha256(results_path),
            "run": RUN,
            "ran_at": report["created_at"],
            "command": "python -m eval.export_demo",
        },
        "missing_fields": MISSING_FIELDS,
        "health": {
            "status": "ok", "repo": config.name, "repo_label": config.label, "repo_url": config.url,
            "rules_checked": len(loaded.rules), "index_ready": True,
            "index_chunks": report.get("index", {}).get("chunk_count"),
            "pinned_commit": config.pinned_commit, "model": report["model"],
            "limits": {"snippet_bytes": MAX_SNIPPET_BYTES, "snippet_lines": MAX_SNIPPET_LINES},
            "session": "demo",
        },
        "repos": {"repos": [{"name": config.name, "label": config.label}]},
        "rules": {
            "repo": config.name, "repo_label": config.label, "repository": loaded.repository,
            "pinned_commit": loaded.pinned_commit, "note": loaded.note,
            "rules": [_rule_json(r) for r in loaded.rules],
        },
        "samples": samples,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, type=Path, help="eval/results/<stamp>.json")
    parser.add_argument("--cases", default=",".join(DEFAULT_CASES), help="comma-separated case ids")
    parser.add_argument("--out-dir", type=Path, default=WEB_DATA_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        demo = build_demo(args.results, [c.strip() for c in args.cases.split(",") if c.strip()])
    except (ExportError, OSError, ValueError, KeyError) as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        return 1
    out = args.out_dir / DEMO_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(demo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {_display(out)}: {len(demo['samples'])} samples from {args.results.name}, every "
          "prompt matched the recorded SHA-256.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
