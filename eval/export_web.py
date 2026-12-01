"""Export one evaluation run to the web app's Evaluation page.

Usage:
    python -m eval.export_web --results eval/results/<stamp>.json
                              [--audit eval/results/<stamp>_audited.json]

Reads a results file written by `python -m eval.run` and, if given, the
audit summary that `python -m eval.audit summary` wrote for the same results
file. Writes two files that the web app imports at build time:

    web/src/data/evaluation.json   dataset, modes, headline numbers, limitations
    web/src/data/prices.json       the price table of eval/prices.json, for the
                                   "est." cost of one check in the interface

Both are overwritten, so after a new evaluation the page updates with this
one command. Only numbers, labels and short fixed texts are written: never
code from the cases or the target repository, and never model explanations.
Runs fully offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT, REPOS_DIR, read_json

WEB_DATA_DIR = PROJECT_ROOT / "web" / "src" / "data"
PRICES_FILE = Path(__file__).resolve().parent / "prices.json"
EVALUATION_FILE = "evaluation.json"
WEB_PRICES_FILE = "prices.json"
FORMAT_VERSION = 1
RESULTS_FORMAT = 2

# How the page names each mode, in the order of eval.modes.ALL_MODES.
MODE_LABELS = {
    "rules_only": "Rules only",
    "retrieval_only": "Retrieval only",
    "reference_only": "Reference examples only",
    "full": "Full",
}
APP_MODE = "full"  # what a check in the app runs: reference examples and retrieved code


class ExportError(RuntimeError):
    pass


def _display_path(path: Path) -> str:
    """Relative to the project when possible, with forward slashes."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.name


def _sha256(path: Path) -> str:
    """SHA-256 of the file as written by eval (LF line endings). A Windows checkout
    with core.autocrlf may hold CRLF, which would otherwise change the hash."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_results(path: Path) -> dict[str, Any]:
    data = read_json(path)
    if not isinstance(data, dict) or data.get("format_version") != RESULTS_FORMAT:
        raise ExportError(
            f"{path.name} is not an eval results file (format_version {RESULTS_FORMAT})."
        )
    for key in ("modes_run", "modes", "cases", "model", "pinned_commit"):
        if key not in data:
            raise ExportError(f"{path.name} has no {key!r}.")
    return data


def load_audit(path: Path, results_path: Path) -> dict[str, Any]:
    """The main table of an audit summary written for this results file."""
    data = read_json(path)
    if not isinstance(data, dict) or "main_table" not in data:
        raise ExportError(
            f"{path.name} is not an audit summary; pass the <stamp>_audited.json that "
            "`python -m eval.audit summary` writes, not the worksheet."
        )
    audited = data.get("results_file") or {}
    if audited.get("name") != results_path.name or audited.get("sha256") != _sha256(results_path):
        raise ExportError(
            f"{path.name} audits {audited.get('name')!r}, not this results file "
            f"({results_path.name})."
        )
    return data


def repository_label(results: dict[str, Any], repos_dir: Path) -> str:
    """The repository's current label when it is still pinned to the evaluated
    commit, otherwise the label stored in the results file."""
    config_path = repos_dir / str(results.get("repo", "")) / "config.json"
    try:
        config = read_json(config_path)
    except (OSError, ValueError):
        return str(results.get("repo_label", results.get("repo", "")))
    if config.get("pinned_commit") == results["pinned_commit"] and config.get("label"):
        return str(config["label"])
    return str(results.get("repo_label", results.get("repo", "")))


def _stats(values: Sequence[int]) -> dict[str, int | None]:
    if not values:
        return {"median": None, "max": None}
    return {"median": round(statistics.median(values)), "max": max(values)}


def latency(results: dict[str, Any], mode: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Model latency and total time per check, over the calls that answered."""
    ok = [
        case["runs"][mode]
        for case in results["cases"]
        if mode in case.get("runs", {}) and case["runs"][mode].get("status") == "ok"
    ]
    model = [r["model_latency_ms"] for r in ok if r.get("model_latency_ms") is not None]
    total = [r["total_ms"] for r in ok if r.get("total_ms") is not None]
    return _stats(model), _stats(total)


def mode_summary(results: dict[str, Any], mode: str, audit: dict[str, Any] | None) -> dict[str, Any]:
    m = results["modes"][mode]
    model_ms, total_ms = latency(results, mode)
    audited = audit is not None and mode in audit["main_table"]
    calls = m.get("calls") or 0
    cost = m.get("cost_usd")
    return {
        "id": mode,
        "label": MODE_LABELS.get(mode, mode),
        "context": results.get("mode_context", {}).get(mode, ""),
        "used_by_app": mode == APP_MODE,
        "calls": calls,
        "violation_cases": m.get("violation_cases", 0),
        "named": m.get("raised_before_validation", 0),
        "proven": m.get("detected", 0),
        "proven_good": audit["main_table"][mode]["proven_good"] if audited else None,
        "clean_cases": m.get("clean_cases", 0),
        "clean_with_findings": m.get("clean_cases_with_findings", 0),
        "wrong_rule_findings": m.get("false_alarms", {}).get(
            "wrong_rule_findings_on_violation_cases", 0
        ),
        "model_errors": m.get("model_errors", 0),
        "model_latency_ms": model_ms,
        "total_ms": total_ms,
        "tokens": m.get("tokens", {"input": 0, "output": 0}),
        "cost_usd": cost,
        "cost_per_check_usd": round(cost / calls, 5) if cost is not None and calls else None,
    }


def build_export(
    results: dict[str, Any],
    results_path: Path,
    audit: dict[str, Any] | None = None,
    audit_path: Path | None = None,
    repos_dir: Path = REPOS_DIR,
) -> dict[str, Any]:
    modes = [m for m in results["modes_run"] if m in results["modes"]]
    if not modes:
        raise ExportError(f"{results_path.name} has no mode results.")
    first = results["modes"][modes[0]]
    price = results.get("price")
    index = results.get("index", {})
    return {
        "format_version": FORMAT_VERSION,
        "source": {
            "results": _display_path(results_path),
            "results_sha256": _sha256(results_path),
            "audit": _display_path(audit_path) if audit_path is not None else None,
            "command": "python -m eval.export_web",
        },
        "stamp": results.get("stamp"),
        "created_at": results.get("created_at"),
        "model": results["model"],
        "repository": {
            "label": repository_label(results, repos_dir),
            "pinned_commit": results["pinned_commit"],
        },
        "rules_checked": results.get("rules_checked"),
        "rule_ids": results.get("rule_ids", []),
        "dataset": {
            "cases": results.get("case_count", len(results["cases"])),
            "violation": first.get("violation_cases", 0),
            "clean": first.get("clean_cases", 0),
            "unclear": first.get("unclear_cases", 0),
            "by_difficulty": [
                {"difficulty": row["difficulty"], "cases": row["cases"]}
                for row in results.get("per_difficulty", [])
            ],
            "by_rule": [
                {"rule_id": row["rule_id"], "cases": row["cases"]}
                for row in results.get("per_rule", [])
            ],
        },
        "setup": {
            "path_hint": bool(results.get("path_hint_used")),
            "retrieval_top_k": results.get("retrieval_top_k"),
            "retrieval_candidates": results.get("retrieval_candidates"),
            "index_chunks": index.get("chunk_count"),
            "embedding_model": index.get("embedding", {}).get("model"),
        },
        "audited": audit is not None,
        "price_basis": price["basis"] if price else None,
        "modes": [mode_summary(results, mode, audit) for mode in modes],
        "limitations": list(results.get("limitations", [])),
    }


def web_prices(path: Path = PRICES_FILE) -> dict[str, Any]:
    data = read_json(path)
    return {
        "note": "Copied from eval/prices.json by python -m eval.export_web. List prices in USD "
        "per million tokens; the interface uses them only for a cost estimate marked est.",
        "as_of": data["as_of"],
        "models": data["models"],
    }


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
                    newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, type=Path, help="eval/results/<stamp>.json")
    parser.add_argument("--audit", type=Path, help="eval/results/<stamp>_audited.json (optional)")
    parser.add_argument("--out-dir", type=Path, default=WEB_DATA_DIR, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        results = load_results(args.results)
        audit = load_audit(args.audit, args.results) if args.audit else None
        export = build_export(results, args.results, audit, args.audit)
        prices = web_prices()
    except (ExportError, OSError, ValueError, KeyError) as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        return 1

    _write(args.out_dir / EVALUATION_FILE, export)
    _write(args.out_dir / WEB_PRICES_FILE, prices)
    audited = "with its audit" if audit else "not audited"
    print(f"Wrote {_display_path(args.out_dir / EVALUATION_FILE)} from {args.results.name} "
          f"({len(export['modes'])} modes, {export['dataset']['cases']} cases, {audited}).")
    print(f"Wrote {_display_path(args.out_dir / WEB_PRICES_FILE)} (prices as of {prices['as_of']}).")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
