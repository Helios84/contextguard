"""Export one evaluation run to the web app's Evaluation page.

Usage:
    python -m eval.export_web --results eval/results/<stamp>.json
                              [--audit eval/results/<stamp>_audited.json]

Reads a results file written by `python -m eval.run` (format 2, or format 3
with repeated runs of the full mode) and, if given, the audit summary that
`python -m eval.audit summary` wrote for the same results file. For format 3
the page gets one row per mode (the full mode's first run, as audited) and a
summary of the full mode over all its runs. Writes two files that the web app imports at build time:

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
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT, REPOS_DIR, read_json

WEB_DATA_DIR = PROJECT_ROOT / "web" / "src" / "data"
PRICES_FILE = Path(__file__).resolve().parent / "prices.json"
EVALUATION_FILE = "evaluation.json"
WEB_PRICES_FILE = "prices.json"
FORMAT_VERSION = 2
RESULTS_FORMATS = (2, 3)
DIFFICULTY_ORDER = ("obvious", "subtle", "hard", "clean", "tricky_clean", "injection", "real", "unclear")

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
    if not isinstance(data, dict) or data.get("format_version") not in RESULTS_FORMATS:
        raise ExportError(
            f"{path.name} is not an eval results file (format_version 2 or 3)."
        )
    per_mode = "modes" if data["format_version"] == 2 else "runs"
    for key in ("modes_run", per_mode, "cases", "model", "pinned_commit"):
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


def metrics_of(results: dict[str, Any], name: str) -> dict[str, Any]:
    """The format-2 numbers of one mode (format 2) or one run (format 3)."""
    if "modes" in results:
        return results["modes"][name]
    return results["runs"][name]["legacy"]


def shown_modes(results: dict[str, Any]) -> list[str]:
    """Format 2: every mode. Format 3: the first run of every mode (full, not full_2)."""
    if "modes" in results:
        return [m for m in results["modes_run"] if m in results["modes"]]
    plan = results.get("plan") or []
    firsts = {p["name"] for p in plan if p.get("repeat", 1) == 1} if plan else set(MODE_LABELS)
    return [n for n in results["modes_run"] if n in results["runs"] and n in firsts]


def dataset_of(results: dict[str, Any], first: dict[str, Any]) -> dict[str, Any]:
    cases = results["cases"]
    if "modes" in results:  # format 2: every mode ran every case
        counts = {"violation": first.get("violation_cases", 0), "clean": first.get("clean_cases", 0),
                  "unclear": first.get("unclear_cases", 0)}
        return {
            "cases": results.get("case_count", len(cases)),
            **counts,
            "by_difficulty": [{"difficulty": r["difficulty"], "cases": r["cases"]}
                              for r in results.get("per_difficulty", [])],
            "by_rule": [{"rule_id": r["rule_id"], "cases": r["cases"]} for r in results.get("per_rule", [])],
        }
    unclear = sum(c["difficulty"] == "unclear" for c in cases)
    violation = sum(bool(c["expected_rules"]) and c["difficulty"] != "unclear" for c in cases)
    difficulty = Counter(c["difficulty"] for c in cases)
    rules = Counter(r for c in cases for r in c["expected_rules"])
    return {
        "cases": len(cases),
        "violation": violation,
        "clean": len(cases) - violation - unclear,
        "unclear": unclear,
        "by_difficulty": [{"difficulty": d, "cases": difficulty[d]} for d in DIFFICULTY_ORDER if difficulty[d]],
        "by_rule": [{"rule_id": r, "cases": rules[r]} for r in results.get("rule_ids", []) if rules[r]],
        "by_input_type": dict(Counter(c.get("input_type", "snippet") for c in cases)),
        "by_source": dict(Counter(c.get("source", "synthetic") for c in cases)),
    }


def full_mode_summary(results: dict[str, Any]) -> dict[str, Any] | None:
    """Format 3: the full mode over all its runs (mean, min and max of each rate)."""
    full = results.get("full_summary")
    if not full:
        return None
    ops = full["operational"]
    # The time of each whole check, as docs/evaluation.md reports it (p50 2.31 s for
    # the run of 2026-11-30), so the page and the docs show the same numbers.
    total = ops["latency_ms"]["check_wall"]
    st = full["stability"]
    return {
        "runs": len(full["runs"]),
        "case_scores": full["case_scores"],
        "finding_scores": full["finding_scores"],
        "stability": {"same_verdict": st["same_verdict"], "cases": st["cases"],
                      "share": st["same_verdict_share"]},
        "latency_ms": {"p50": total["p50"], "p95": total["p95"], "max": total["max"]},
        "model_time_share": ops["model_time_share"],
        "calls": ops["calls"],
        "errors": ops["errors"],
        "cost_per_check_usd": ops["cost_per_check_usd"],
        "total_cost_usd": round(sum(r["operational"]["cost_usd"] or 0 for r in results["runs"].values()), 4),
    }


def mode_summary(results: dict[str, Any], mode: str, audit: dict[str, Any] | None) -> dict[str, Any]:
    m = metrics_of(results, mode)
    model_ms, total_ms = latency(results, mode)
    audited = audit is not None and mode in audit["main_table"]
    calls = m.get("calls") or 0
    cost = m.get("cost_usd")
    return {
        "id": mode,
        "label": MODE_LABELS.get(mode, mode),
        "cases": m.get("cases"),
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
    modes = shown_modes(results)
    if not modes:
        raise ExportError(f"{results_path.name} has no mode results.")
    first = metrics_of(results, modes[0])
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
        "dataset": dataset_of(results, first),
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
        "full_mode": full_mode_summary(results),
        "limitations": [ui_text(text) for text in results.get("limitations", [])],
    }


# The interface never uses the word "AI" (see the product-text tests in web/), so that
# it cannot be read as an AI-detection tool. Results files written before report.py
# changed its wording still say "an AI assistant" in one limitation; the page shows the
# same fact in the interface's words.
UI_WORDING = {"an AI assistant": "a language-model assistant"}


def ui_text(text: str) -> str:
    for old, new in UI_WORDING.items():
        text = text.replace(old, new)
    return text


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
