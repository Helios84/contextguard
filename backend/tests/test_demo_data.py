"""The web app's demo data (web/src/data/demo.json) must be real saved outputs.

eval/export_demo.py writes it from a results file; these tests read both files
(no clone, no index, no model) and prove that every number and finding shown in
mock mode is the one the run recorded, and that no target-repository code is
stored.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from backend.config import PROJECT_ROOT, load_config, load_rules, read_json

DEMO_PATH = PROJECT_ROOT / "web" / "src" / "data" / "demo.json"


@pytest.fixture(scope="module")
def demo() -> dict[str, Any]:
    return read_json(DEMO_PATH)


@pytest.fixture(scope="module")
def results(demo: dict[str, Any]) -> dict[str, Any]:
    return read_json(PROJECT_ROOT / demo["source"]["results"])


def test_demo_names_its_results_file_by_hash(demo: dict[str, Any]) -> None:
    path = PROJECT_ROOT / demo["source"]["results"]
    digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert demo["source"]["results_sha256"] == digest
    assert demo["source"]["run"] == "full"
    assert demo["missing_fields"]  # what the results file does not keep is said, not invented


def test_every_sample_is_the_saved_answer_of_the_run(demo: dict[str, Any], results: dict[str, Any]) -> None:
    rows = {row["id"]: row for row in results["cases"]}
    assert [s["id"] for s in demo["samples"]] == ["r1_obvious", "r4_obvious", "clean_service", "diff_added_r1"]
    for sample in demo["samples"]:
        run = rows[sample["case_id"]]["runs"]["full"]
        result = sample["result"]
        assert result["prompt_sha256"] == run["prompt_sha256"]
        assert result["usage"] == {"input_tokens": run["input_tokens"], "output_tokens": run["output_tokens"]}
        assert result["timings_ms"] == run["timings_ms"]
        assert result["latency_ms"] == run["model_latency_ms"]
        assert result["evidence_filtered"] == run["filtered"]
        assert [(f["rule_id"], f["snippet_start_line"], f["snippet_end_line"], f["explanation"], f["confidence"])
                for f in result["findings"]] == [
            (f["rule_id"], f["start_line"], f["end_line"], f["explanation"], f["confidence"]) for f in run["findings"]
        ]
        for got, saved in zip(result["findings"], run["findings"], strict=True):
            assert [(e["evidence_id"], e["source"], e["path"], e["start_line"], e["end_line"]) for e in got["evidence"]] == [
                (e["evidence_id"], e["source"], e["path"], e["start_line"], e["end_line"]) for e in saved["evidence"]
            ]
            assert got["snippet_quote"] is None  # not kept by the run: left empty, never made up
        assert len(result["dropped"]) == len(run["dropped"])
        assert result["model"] == results["model"]


def test_no_target_repository_code_is_stored(demo: dict[str, Any]) -> None:
    for sample in demo["samples"]:
        result = sample["result"]
        assert all(block["lines"] is None for block in result["evidence"])
        assert all(e["block"]["lines"] is None and e["quote"] is None
                   for f in result["findings"] for e in f["evidence"])


def test_repository_and_rules_are_the_real_ones(demo: dict[str, Any]) -> None:
    # config.json and rules.json only: CI has no clone of the target repository.
    config = load_config(demo["health"]["repo"])
    rules = load_rules(demo["health"]["repo"]).rules
    assert demo["health"]["repo_label"] == config.label
    assert demo["health"]["pinned_commit"] == config.pinned_commit
    assert [(r["id"], r["title"], r["description"]) for r in demo["rules"]["rules"]] == [
        (r.id, r.name, r.text) for r in rules
    ]
    text = json.dumps(demo)
    for invented in ("demo-org", "invoice-service", "update_customer"):
        assert invented not in text
