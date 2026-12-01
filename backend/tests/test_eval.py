"""Tests for the mini evaluation in eval/.

No test calls the real API: a fake client answers from markers in the
snippet. A tiny fictional repository is built in a temporary folder, so the
real target clone is never touched.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

import eval.run as eval_cli
from backend.checking.model import Settings
from backend.checking.pipeline import prepare_snippet
from backend.config import PROJECT_ROOT, Repository, load_repository, load_rules
from backend.indexing.chunking import Chunk
from backend.indexing.store import Hit
from eval.dataset import CASES_FILE, PATH_HINT, Case, CaseSet, load_cases, snippet_text
from eval.metrics import (
    CaseRun,
    FindingRecord,
    disagreements,
    located,
    mode_metrics,
    outcome,
    per_difficulty,
    per_rule,
)
from eval.results import ResultsExist, build_report, render_markdown, write_new
from eval.run import load_price, prepare, run_eval

COMMIT = "e" * 40
FAKE_KEY = "fake-test-key-not-a-real-secret-0123456789"
SETTINGS = Settings(api_key=FAKE_KEY, model="claude-test-model")

SERVICE_PY = "\n".join(
    [
        "import uuid",  # 1
        "",
        "from shop.coupon.repository import CouponRepository",
        "",
        "",
        "class CouponService:",
        "    async def get(self, session, id):",
        "        repository = CouponRepository.from_session(session)",  # 8
        "        return await repository.get_by_id(id)",
        "",
        "",
        "coupon = CouponService()",  # 12
    ]
)
REPOSITORY_PY = "\n".join(
    [
        "from sqlalchemy import select",
        "",
        "class CouponRepository:",
        "    async def get_by_id(self, id):",
        "        return await self.get_one_or_none(select(Coupon).where(Coupon.id == id))",  # 5
    ]
)
# Fictional "legacy" code inside the clone; the source case points at lines 3-6,
# and its snippet is "# shop/legacy/service.py" followed by those lines.
LEGACY_PY = "\n".join(
    [
        '"""Legacy module."""',
        "",
        "class LegacyService:",  # 3 -> snippet line 2
        "    async def get(self, session, id):",
        "        result = await session.execute(select(Legacy))  # LEGACY-MARK",  # 5 -> 4
        "        return result",  # 6 -> 5
    ]
)
RULES = {
    "repository": "example/shop",
    "pinned_commit": COMMIT,
    "rules": [
        {
            "id": "Q1",
            "name": "Queries only in repository files",
            "text": "Services must not build or run queries; they call a repository.",
            "source": "fictional",
            "examples": [
                {"file": "shop/coupon/service.py", "line": 8},
                {"file": "shop/coupon/repository.py", "line": 5},
            ],
        },
        {
            "id": "Q2",
            "name": "Imports at the top",
            "text": "Keep imports at the top of the module.",
            "source": "fictional",
            "examples": [{"file": "shop/coupon/service.py", "line": 1}],
        },
    ],
}
VIOLATION_PY = "\n".join(
    [
        "class CouponService:",
        "    async def get(self, session, id):",
        "        statement = select(Coupon).where(Coupon.id == id)  # V-MARK",  # 3
        "        result = await session.execute(statement)",
        "        return result.scalar_one_or_none()",
    ]
)
CLEAN_PY = "\n".join(
    [
        "class CouponService:",
        "    async def get(self, session, id):  # CLEAN-MARK",
        "        repository = CouponRepository.from_session(session)",
        "        return await repository.get_by_id(id)",
    ]
)
RETRIEVED = Chunk(
    repo="demo",
    path="shop/order/service.py",
    start_line=40,
    end_line=41,
    kind="method",
    name="OrderService.get",
    text="    async def get(self, session, id):\n        return await repo.get_by_id(id)",
)
# The index also holds the legacy method itself; leave-one-out must drop it.
LEGACY_CHUNK = Chunk(
    repo="demo",
    path="shop/legacy/service.py",
    start_line=4,
    end_line=6,
    kind="method",
    name="LegacyService.get",
    text="\n".join(LEGACY_PY.split("\n")[3:6]),
)
CASES = {
    "repo": "demo",
    "cases": [
        {"id": "v1", "file": "v1.py", "expected_rules": ["Q1"], "expected_lines": [3, 4],
         "difficulty": "obvious", "note": "query in a service"},
        {"id": "c1", "file": "c1.py", "expected_rules": [], "expected_lines": None,
         "difficulty": "clean", "note": "uses the repository"},
        {"id": "legacy", "source": {"path": "shop/legacy/service.py", "start_line": 3,
         "end_line": 6}, "expected_rules": ["Q1"], "expected_lines": [4, 4],
         "difficulty": "real", "note": "real-style case read from the clone"},
    ],
}


def q1_finding(start: int, end: int, quote: str) -> dict[str, Any]:
    return {
        "rule_id": "Q1",
        "snippet_start_line": start,
        "snippet_end_line": end,
        "snippet_quote": quote,
        "explanation": "The service runs a query itself.",
        "evidence": [
            {"evidence_id": "E1", "start_line": 8, "end_line": 8,
             "quote": "repository = CouponRepository.from_session(session)"}
        ],
        "confidence": "high",
    }


class MarkerClient:
    """Answers from markers in the <snippet> section of the prompt.

    answers maps (marker, mode) to findings, with the mode read from the prompt;
    errors maps a marker to an exception raised instead.
    """

    def __init__(
        self,
        answers: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
        errors: dict[str, Exception] | None = None,
    ) -> None:
        self.answers = answers or {}
        self.errors = errors or {}
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        user = kwargs["messages"][0]["content"]
        tag = "snippet" if "<snippet>" in user else "diff"  # a diff case sends <diff>
        snippet = user.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        no_reference = "<reference_examples>\n(none)" in user
        no_retrieved = "<retrieved_code>\n(none)" in user
        mode = {
            (True, True): "rules_only",
            (True, False): "retrieval_only",
            (False, True): "reference_only",
            (False, False): "full",
        }[(no_reference, no_retrieved)]
        for marker, error in self.errors.items():
            if marker in snippet:
                raise error
        findings: list[dict[str, Any]] = []
        for (marker, wanted), items in self.answers.items():
            if marker in snippet and wanted == mode:
                findings = items
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=json.dumps({"findings": findings}))],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
        )


def retriever(query: str, k: int) -> list[Hit]:
    return [Hit(LEGACY_CHUNK, 0.99), Hit(RETRIEVED, 0.9)][:k]


@pytest.fixture()
def repo(tmp_path: Path) -> Repository:
    clone = tmp_path / "clone"
    for rel, text in {
        "shop/coupon/service.py": SERVICE_PY,
        "shop/coupon/repository.py": REPOSITORY_PY,
        "shop/legacy/service.py": LEGACY_PY,
    }.items():
        (clone / rel).parent.mkdir(parents=True, exist_ok=True)
        (clone / rel).write_text(text, encoding="utf-8")
    folder = tmp_path / "repos" / "demo"
    folder.mkdir(parents=True)
    config = {"name": "demo", "label": "example/shop", "path": str(clone),
              "pinned_commit": COMMIT, "include": ["shop/"]}
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (folder / "rules.json").write_text(json.dumps(RULES), encoding="utf-8")
    return load_repository("demo", tmp_path / "repos", environ={})


@pytest.fixture()
def cases_file(tmp_path: Path) -> Path:
    folder = tmp_path / "cases"
    folder.mkdir()
    (folder / "v1.py").write_text(VIOLATION_PY, encoding="utf-8")
    (folder / "c1.py").write_text(CLEAN_PY, encoding="utf-8")
    path = folder / "cases.json"
    path.write_text(json.dumps(CASES), encoding="utf-8")
    return path


def at_pinned(_: Path) -> str:
    return COMMIT


def evaluate(
    repo: Repository,
    cases_file: Path,
    client: MarkerClient,
    tmp_path: Path,
    modes: tuple[str, ...] = ("reference_only", "full"),
):
    case_set = load_cases(cases_file, repo)
    snippets = prepare(repo, case_set, cases_file.parent, at_pinned)
    runs = run_eval(
        repo, case_set, snippets, modes=modes,
        settings=SETTINGS, client=client, retriever=retriever, run_stamp="test",
        head_reader=at_pinned, log_path=tmp_path / "checks.jsonl",
        progress_path=tmp_path / "progress.jsonl", echo=lambda _: None,
    )
    return case_set, runs


# ---- metrics math -----------------------------------------------------------


def _case(id: str, rules: list[str], lines: list[int] | None, difficulty: str = "obvious") -> Case:
    return Case(id=id, file=f"{id}.py", expected_rules=rules, expected_lines=lines,
                difficulty=difficulty, note="n")


def _finding(rule: str, start: int, end: int) -> FindingRecord:
    return FindingRecord(rule_id=rule, start_line=start, end_line=end, confidence="high",
                         explanation="x", evidence=[])


def _ok(case_id: str, *findings: FindingRecord, mode: str = "full", **kw: Any) -> CaseRun:
    return CaseRun(case_id=case_id, mode=mode, status="ok", findings=list(findings),
                   input_tokens=1000, output_tokens=100, model_latency_ms=kw.pop("ms", 1000),
                   total_ms=1200, **kw)


def _err(case_id: str, mode: str = "full") -> CaseRun:
    return CaseRun(case_id=case_id, mode=mode, status="error", error_reason="timeout",
                   error="The model call timed out.", total_ms=500)


def test_metrics_math() -> None:
    cases = [
        _case("a", ["R1"], [10, 12]),
        _case("b", ["R2"], [5, 5], "subtle"),
        _case("c", ["R3"], [1, 1], "subtle"),
        _case("d", [], None, "clean"),
        _case("e", [], None, "clean"),
    ]
    from eval.metrics import DroppedRecord

    runs = {
        "a": _ok("a", _finding("R1", 11, 11), _finding("R4", 3, 3), ms=1000),  # detected + wrong rule
        "b": _ok("b", _finding("R2", 40, 41), ms=3000),  # detected, not located
        "c": _ok("c", dropped=[DroppedRecord(rule_id="R3", start_line=1, end_line=1,
                                             reason="evidence E7 quote not found in lines 3-4")]),
        "d": _ok("d"),  # clean_ok
        "e": _ok("e", _finding("R5", 2, 2), _finding("R1", 4, 4)),  # false alarm, 2 findings
    }
    m = mode_metrics(cases, runs, {"input_per_mtok": 2.0, "output_per_mtok": 10.0})

    assert m["detected"] == 2 and m["violation_cases"] == 3
    assert m["detection_rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert m["located"] == 1
    assert m["clean_ok"] == 1 and m["clean_cases_with_findings"] == 1
    assert m["false_alarms"] == {
        "findings_on_clean_cases": 2, "wrong_rule_findings_on_violation_cases": 1, "total": 3
    }
    assert m["correct"] == 3  # a, b, d
    assert m["no_confident_finding"] == 2  # c, d
    assert m["evidence"]["model_findings"] == 6 and m["evidence"]["kept"] == 5
    assert m["evidence"]["pass_rate"] == pytest.approx(5 / 6, abs=1e-4)
    assert m["evidence"]["dropped_by_reason"] == {"evidence E# quote not found in lines #-#": 1}
    assert m["tokens"] == {"input": 5000, "output": 500}
    assert m["cost_usd"] == pytest.approx((5000 * 2 + 500 * 10) / 1e6)
    assert m["latency_ms"]["model"]["max"] == 3000
    assert m["latency_ms"]["model"]["mean"] == 1400  # (1000 + 3000 + 1000 + 1000 + 1000) / 5


def test_line_tolerance_for_located() -> None:
    case = _case("a", ["R1"], [10, 12])
    assert located(case, _ok("a", _finding("R1", 14, 14)))  # 2 lines after the range
    assert not located(case, _ok("a", _finding("R1", 15, 15)))


def test_model_error_is_never_a_correct_answer() -> None:
    violation, clean = _case("v", ["R1"], [1, 1]), _case("c", [], None, "clean")
    runs = {"v": _err("v"), "c": _err("c")}
    assert outcome(clean, runs["c"]) == "error"  # not "clean_ok"
    m = mode_metrics([violation, clean], runs, None)
    assert m["correct"] == 0
    assert m["clean_ok"] == 0 and m["detected"] == 0
    assert m["detection_rate"] == 0.0  # errors stay in the denominator
    assert m["no_confident_finding"] == 0  # an error is not "No confident finding"
    assert m["model_errors"] == 2 and m["model_errors_by_reason"] == {"timeout": 2}
    assert m["cost_usd"] is None  # unknown price: no made-up number
    table = per_difficulty([violation, clean], {"full": runs, "reference_only": runs})
    assert all(row["correct_full"] == 0 for row in table)


def test_per_rule_and_disagreements() -> None:
    cases = [_case("a", ["R1"], [1, 2]), _case("d", [], None, "clean")]
    runs = {
        "full": {"a": _ok("a", _finding("R1", 1, 1)), "d": _ok("d")},
        "reference_only": {
            "a": _ok("a", mode="reference_only"),
            "d": _ok("d", _finding("R1", 3, 3), mode="reference_only"),
        },
    }
    rows = {r["rule_id"]: r for r in per_rule(["R1", "R2"], cases, runs)}
    assert rows["R1"] == {"rule_id": "R1", "cases": 1,
                          "cases_full": 1, "cases_reference_only": 1,
                          "detected_full": 1, "raised_full": 1,
                          "false_alarms_full": 0,
                          "detected_reference_only": 0, "raised_reference_only": 0,
                          "false_alarms_reference_only": 1}
    assert rows["R2"]["cases"] == 0
    diff = disagreements(cases, runs)
    assert [d["case_id"] for d in diff] == ["a", "d"]
    assert diff[0]["explanation"] == "full: R1 line 1; reference_only: no confident finding"


# ---- cases ------------------------------------------------------------------


def test_source_lines_are_read_from_the_clone_at_run_time(
    repo: Repository, cases_file: Path
) -> None:
    case_set = load_cases(cases_file, repo)
    legacy = next(c for c in case_set.cases if c.id == "legacy")
    text = snippet_text(legacy, cases_file.parent, repo)
    assert text.split("\n")[0] == "# shop/legacy/service.py"  # path hint added at run time
    assert text.split("\n")[3].endswith("# LEGACY-MARK")
    assert "LEGACY-MARK" not in cases_file.read_text(encoding="utf-8")

    # Change the clone: the next read sees the change, so nothing was cached or stored.
    path = repo.clone_path / "shop/legacy/service.py"
    path.write_text(LEGACY_PY.replace("LEGACY-MARK", "CHANGED"), encoding="utf-8")
    assert "CHANGED" in snippet_text(legacy, cases_file.parent, repo)


def test_cases_file_cannot_hold_code_and_must_match_the_repo(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval.dataset import DatasetError

    data = json.loads(cases_file.read_text(encoding="utf-8"))
    data["cases"][2]["source"]["code"] = "class LegacyService: ..."
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(DatasetError, match="code"):
        load_cases(bad, repo)

    data = dict(CASES, repo="other")
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(DatasetError, match="not 'demo'"):
        load_cases(bad, repo)

    data = json.loads(json.dumps(CASES))
    data["cases"][0]["expected_rules"] = ["Q9"]
    bad.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(DatasetError, match="unknown rule"):
        load_cases(bad, repo)


def test_project_cases_file_is_valid() -> None:
    """The real cases file: schema, rule ids, inputs that parse, labels that point at
    the inputs, the planned mix of cases, and no stored repository code."""
    from collections import Counter

    from backend.checking.diff_check import checkable
    from backend.checking.diff_parser import parse_diff
    from backend.config import read_json

    case_set = CaseSet.model_validate(read_json(CASES_FILE))
    rule_ids = {r.id for r in load_rules(case_set.repo).rules}
    for case in case_set.cases:
        assert set(case.expected_rules) <= rule_ids
        if case.location is not None:
            assert case.source == "real_polar" and case.file is None  # location only
            continue
        text = (CASES_FILE.parent / case.file).read_text(encoding="utf-8")
        if case.is_diff:
            files = {f.path: f for f in checkable(parse_diff(text))}
            for rule in case.expected_rules:
                first, last = case.lines_for(rule)
                added = {line.number for line in files[case.expected_path].lines if line.added}
                assert first in added and last in added, case.id
            continue
        lines = prepare_snippet(text)
        assert PATH_HINT.match(lines[0]), case.file
        for rule in case.expected_rules:
            first, last = case.lines_for(rule)
            assert 2 <= first <= last <= len(lines), case.id

    cases = case_set.cases
    v1 = [c for c in cases if c.set == "v1"]
    assert len(v1) == 21 and all(c.v1_difficulty for c in v1)
    synthetic = Counter(
        c.expected_rules[0] for c in cases
        if c.source == "synthetic" and c.input_type == "snippet" and c.is_violation
    )
    # Eight per rule; R3 has seven since the review of 2026-11-30 dropped one case.
    assert synthetic == {"R1": 8, "R2": 8, "R3": 7, "R4": 8, "R5": 8}
    difficulties = Counter(c.difficulty for c in cases)
    assert difficulties["injection"] >= 4
    assert difficulties["clean"] + difficulties["tricky_clean"] >= 12
    assert sum(c.source == "real_polar" for c in cases) >= 6
    assert sum(c.is_diff for c in cases) >= 8
    assert all(c.labelled_by and c.category and c.rationale for c in cases)


# ---- running ----------------------------------------------------------------


def test_run_eval_two_calls_per_case_and_only_retrieval_differs(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    client = MarkerClient(
        answers={
            ("V-MARK", "full"): [q1_finding(3, 4, "statement = select(Coupon).where(Coupon.id == id)")],
            ("LEGACY-MARK", "full"): [q1_finding(4, 4, "result = await session.execute(select(Legacy))")],
            ("LEGACY-MARK", "reference_only"): [q1_finding(4, 4, "result = await session.execute(select(Legacy))")],
        }
    )
    case_set, runs = evaluate(repo, cases_file, client, tmp_path)

    assert len(client.calls) == 2 * len(case_set.cases)  # no retries, no extra calls
    systems = {c["system"] for c in client.calls}
    assert len(systems) == 1  # same rules and instructions in both modes
    off_user, on_user = client.calls[0]["messages"][0]["content"], client.calls[1]["messages"][0]["content"]
    assert "<retrieved_code>\n(none)" in off_user and "shop/order/service.py" in on_user
    assert on_user.split("<retrieved_code>")[0] == off_user.split("<retrieved_code>")[0]

    assert outcome(case_set.cases[0], runs["full"]["v1"]) == "detected"
    assert outcome(case_set.cases[0], runs["reference_only"]["v1"]) == "missed"
    assert outcome(case_set.cases[1], runs["full"]["c1"]) == "clean_ok"
    # Leave-one-out: only the source case loses its own chunk; fictional cases keep it.
    legacy_on = runs["full"]["legacy"]
    assert [(e.path, e.start_line) for e in legacy_on.excluded] == [("shop/legacy/service.py", 4)]
    assert [r.path for r in legacy_on.retrieved] == ["shop/order/service.py"]
    assert legacy_on.self_retrieved is False
    assert "shop/legacy/service.py" in [r.path for r in runs["full"]["v1"].retrieved]
    assert runs["full"]["v1"].excluded == []
    assert runs["reference_only"]["legacy"].excluded == []
    lines = (tmp_path / "progress.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 6


def test_failed_call_is_recorded_not_retried(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    client = MarkerClient(errors={"CLEAN-MARK": RuntimeError("boom")})
    case_set, runs = evaluate(repo, cases_file, client, tmp_path)
    assert len(client.calls) == 6
    for mode in ("full", "reference_only"):
        run = runs[mode]["c1"]
        assert run.status == "error" and run.error_reason == "failed"
        assert outcome(case_set.cases[1], run) == "error"


def test_auth_error_stops_the_run(repo: Repository, cases_file: Path, tmp_path: Path) -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.AuthenticationError(
        f"bad key {FAKE_KEY}", response=httpx2.Response(401, request=request), body=None
    )
    client = MarkerClient(errors={"V-MARK": error})
    with pytest.raises(eval_cli.EvalError) as exc_info:
        evaluate(repo, cases_file, client, tmp_path)
    assert len(client.calls) == 1
    assert FAKE_KEY not in str(exc_info.value)


def test_clone_at_wrong_commit_fails_before_any_call(repo: Repository, cases_file: Path) -> None:
    case_set = load_cases(cases_file, repo)
    with pytest.raises(eval_cli.EvalError, match="must be at"):
        prepare(repo, case_set, cases_file.parent, lambda _: "f" * 40)


# ---- results ----------------------------------------------------------------


def _report(repo: Repository, cases_file: Path, tmp_path: Path) -> dict[str, Any]:
    quote = "result = await session.execute(select(Legacy))"
    client = MarkerClient(answers={("LEGACY-MARK", "full"): [q1_finding(4, 4, quote)]})
    case_set, runs = evaluate(repo, cases_file, client, tmp_path)
    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"], "system_prompt_sha256": {"reference_only": "0" * 64, "full": "0" * 64},
        "retrieval_top_k": 5, "index": {"chunk_count": 1},
        "cases_file": {"path": "cases.json", "sha256": "1" * 64},
        "path_hint_used": True,
        "path_hint": "on: every snippet starts with a path comment.",
        "leave_one_out": "Same-file overlapping chunks are left out.",
    }
    return build_report(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs,
                        price=None)


def test_results_hold_no_snippet_or_repository_code(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    report = _report(repo, cases_file, tmp_path)
    dumped = json.dumps(report) + render_markdown(report)
    for code in ("LEGACY-MARK", "select(Legacy)", "V-MARK", "CouponRepository.from_session"):
        assert code not in dumped
    assert report["cases"][2]["location"] == {"path": "shop/legacy/service.py", "start_line": 3,
                                              "end_line": 6}
    assert report["cases"][2]["source"] == "real_polar"
    md = render_markdown(report)
    assert "Checked against 2 project rules (Q1, Q2)" in md
    assert "No problems found" not in md
    assert "**legacy**" in md  # detected with retrieval on, missed with it off
    assert "Path hint:" in md and "shop/legacy/service.py:4-6" in md  # left-out chunk listed


def test_results_file_is_never_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "results" / "2026-01-01_1000.json"
    write_new(path, "first\n")
    with pytest.raises(ResultsExist):
        write_new(path, "second\n")
    assert path.read_text(encoding="utf-8") == "first\n"


def test_cli_refuses_to_run_when_results_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import datetime

    fixed = datetime(2026, 1, 1, 10, 0).astimezone()

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return fixed

    monkeypatch.setattr(eval_cli, "datetime", FixedClock)
    results = tmp_path / "results"
    results.mkdir()
    (results / "2026-01-01_1000.json").write_text("old\n", encoding="utf-8")
    repo_name = CaseSet.model_validate(json.loads(CASES_FILE.read_text(encoding="utf-8"))).repo
    called: list[str] = []
    monkeypatch.setattr(eval_cli, "prepare", lambda *a: called.append("prepare"))

    code = eval_cli.main(["--repo", repo_name, "--results-dir", str(results)])
    assert code == 1 and not called
    assert "never overwritten" in capsys.readouterr().err
    assert (results / "2026-01-01_1000.json").read_text(encoding="utf-8") == "old\n"


def test_cli_unknown_repo(capsys: pytest.CaptureFixture[str]) -> None:
    assert eval_cli.main(["--repo", "no-such-repo"]) == 2
    assert "Unknown repository" in capsys.readouterr().err


def test_price_lookup_exact_then_family(tmp_path: Path) -> None:
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"as_of": "2026-01-01", "models": {
        "claude-x-5": {"input_per_mtok": 2.0, "output_per_mtok": 10.0},
        "claude-x-5-5": {"input_per_mtok": 3.0, "output_per_mtok": 15.0},
    }}), encoding="utf-8")
    assert load_price("claude-x-5-5", prices)["input_per_mtok"] == 3.0
    family = load_price("claude-x-5-7", prices)
    assert family["model"] == "claude-x-5" and "Verify" in family["basis"]
    assert load_price("other-model", prices) is None
    assert PROJECT_ROOT / "eval" / "prices.json" == eval_cli.PRICES_FILE

    # An entry may carry its own date and source; only the two prices are returned.
    prices.write_text(json.dumps({"as_of": "2026-01-01", "models": {
        "claude-x-5-5": {"input_per_mtok": 3.0, "output_per_mtok": 15.0,
                         "as_of": "2026-03-01", "source": "price table"},
    }}), encoding="utf-8")
    dated = load_price("claude-x-5-5", prices)
    assert dated == {"model": "claude-x-5-5", "input_per_mtok": 3.0, "output_per_mtok": 15.0,
                     "basis": "claude-x-5-5 list price (2026-03-01, price table)"}


def test_leave_one_out_drops_only_overlapping_chunks_of_the_same_file() -> None:
    from eval.dataset import RepoSource
    from eval.leave_one_out import LeaveOneOut

    def chunk(path: str, start: int, end: int) -> Hit:
        return Hit(Chunk(repo="demo", path=path, start_line=start, end_line=end, kind="method",
                         name="f", text="x"), 0.5)

    hits = [chunk("a.py", 10, 20), chunk("a.py", 30, 40), chunk("b.py", 10, 20),
            chunk("a.py", 18, 25), chunk("c.py", 1, 2), chunk("d.py", 1, 2)]
    asked: list[int] = []

    def base(query: str, k: int) -> list[Hit]:
        asked.append(k)
        return hits[:k]

    loo = LeaveOneOut(base, RepoSource(path="a.py", start_line=15, end_line=22))
    kept = loo("query", 3)
    assert asked[0] > 3  # asks for extra candidates to fill the gap
    assert [(h.chunk.path, h.chunk.start_line) for h in kept] == [
        ("a.py", 30), ("b.py", 10), ("c.py", 1)
    ]
    assert [(h.chunk.path, h.chunk.start_line) for h in loo.excluded] == [
        ("a.py", 10), ("a.py", 18)
    ]


def test_unclear_case_is_kept_out_of_the_main_rates() -> None:
    from eval.metrics import unclear_cases

    cases = [_case("v", ["R1"], [1, 1]), _case("c", [], None, "clean"),
             _case("u", [], None, "unclear")]
    on = {"v": _ok("v", _finding("R1", 1, 1)), "c": _ok("c"),
          "u": _ok("u", _finding("R2", 9, 9))}
    m = mode_metrics(cases, on, None)
    assert m["cases"] == 2 and m["unclear_cases"] == 1 and m["calls"] == 3
    assert m["correct"] == 2
    assert m["false_alarms"]["total"] == 0  # the unclear finding is not a false alarm here
    assert m["no_confident_finding"] == 1
    assert m["tokens"]["input"] == 3000  # but its call is still paid for and counted
    assert m["evidence"]["kept"] == 2
    assert outcome(cases[2], on["u"]) == "unclear_finding"

    off = {k: v.model_copy(update={"mode": "reference_only"}) for k, v in on.items()}
    runs = {"full": on, "reference_only": off}
    rows = {r["difficulty"]: r for r in per_difficulty(cases, runs)}
    assert rows["unclear"]["correct_full"] is None
    assert [r["rule_id"] for r in per_rule(["R2"], cases, runs) if r["false_alarms_full"]] == []
    said = unclear_cases(cases, runs)
    assert said[0]["case_id"] == "u" and said[0]["modes"]["full"]["said"] == "R2 line 9"
    assert said[0]["modes"]["full"]["findings"][0]["explanation"] == "x"


# ---- modes and path hint ------------------------------------------------------


def test_parse_modes_keeps_the_standard_order() -> None:
    from eval.modes import parse_modes

    assert parse_modes("full, rules_only") == ("rules_only", "full")
    with pytest.raises(ValueError, match="Unknown mode"):
        parse_modes("full,retrieval_on")


def test_rules_only_shows_no_project_code_and_drops_unbacked_findings(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    ALL_MODES = ("rules_only", "reference_only", "full")  # retrieval_only is tested below
    finding = q1_finding(3, 4, "statement = select(Coupon).where(Coupon.id == id)")
    client = MarkerClient(answers={("V-MARK", m): [finding] for m in ALL_MODES})
    case_set, runs = evaluate(repo, cases_file, client, tmp_path, modes=ALL_MODES)

    assert len(client.calls) == 3 * len(case_set.cases)
    assert len({c["system"] for c in client.calls}) == 1  # same rules and instructions
    rules_user = client.calls[0]["messages"][0]["content"]
    assert "<reference_examples>\n(none)" in rules_user
    assert "<retrieved_code>\n(none)" in rules_user
    assert "CouponRepository" not in rules_user  # no project code at all

    v1 = {m: runs[m]["v1"] for m in ALL_MODES}
    assert v1["rules_only"].reference_blocks == 0 and v1["reference_only"].reference_blocks == 2
    # Evidence validation is unchanged: E1 does not exist in rules_only, so it is dropped.
    assert v1["rules_only"].findings == []
    assert "was not provided in the prompt" in v1["rules_only"].dropped[0].reason
    assert [f.rule_id for f in v1["reference_only"].findings] == ["Q1"]

    m = mode_metrics(case_set.cases, runs["rules_only"], None)
    assert m["detected"] == 0 and m["raised_before_validation"] == 1
    assert m["evidence"]["dropped_for_evidence"] == 1
    assert outcome(case_set.cases[0], v1["rules_only"]) == "missed"  # raised is not detected

    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"],
        "system_prompt_sha256": {mode: "0" * 64 for mode in ALL_MODES},
        "retrieval_top_k": 5, "index": {}, "cases_file": {"path": "c.json", "sha256": "1" * 64},
        "path_hint_used": False, "path_hint": "off", "leave_one_out": "on",
    }
    report = build_report(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs,
                          price=None)
    md = render_markdown(report)
    assert "## What the differences mean" in md
    assert "**rules_only → reference_only**" in md and "**reference_only → full**" in md
    assert "Raised by the model before validation" in md
    assert "Path hint off" in md


def test_rules_only_is_eval_only_and_leaves_the_repository_unchanged(repo: Repository) -> None:
    from backend.checking.prompt import system_prompt
    from eval.modes import mode_repo

    stripped = mode_repo(repo, "rules_only")
    assert all(not r.examples for r in stripped.rules.rules)
    assert all(r.examples for r in repo.rules.rules)  # the original is untouched
    assert system_prompt("x", stripped.rules.rules) == system_prompt("x", repo.rules.rules)
    assert mode_repo(repo, "full") is repo


def test_no_path_hint_removes_the_comment_and_moves_expected_lines(
    repo: Repository, tmp_path: Path
) -> None:
    from eval.dataset import DatasetError, without_path_hint

    folder = tmp_path / "hinted"
    folder.mkdir()
    (folder / "h1.py").write_text("# shop/coupon/service.py\n" + VIOLATION_PY, encoding="utf-8")
    (folder / "bare.py").write_text(CLEAN_PY, encoding="utf-8")
    data = {"repo": "demo", "cases": [
        {"id": "h1", "file": "h1.py", "expected_rules": ["Q1"], "expected_lines": [4, 5],
         "difficulty": "obvious", "note": "n"},
        {"id": "legacy", "source": {"path": "shop/legacy/service.py", "start_line": 3,
         "end_line": 6}, "expected_rules": ["Q1"], "expected_lines": [4, 4],
         "difficulty": "real", "note": "n"},
        {"id": "bare", "file": "bare.py", "expected_rules": [], "expected_lines": None,
         "difficulty": "clean", "note": "n"},
    ]}
    (folder / "cases.json").write_text(json.dumps(data), encoding="utf-8")
    case_set = load_cases(folder / "cases.json", repo)
    h1, legacy, bare = case_set.cases

    assert snippet_text(h1, folder, repo, path_hint=False) == VIOLATION_PY
    assert snippet_text(h1, folder, repo).startswith("# shop/coupon/service.py\n")
    no_hint = snippet_text(legacy, folder, repo, path_hint=False).split("\n")
    assert no_hint[0] == "class LegacyService:" and no_hint[2].endswith("# LEGACY-MARK")
    with pytest.raises(DatasetError, match="path comment"):
        snippet_text(bare, folder, repo, path_hint=False)

    shifted = {c.id: c.expected_lines for c in without_path_hint(case_set).cases}
    assert shifted == {"h1": (3, 4), "legacy": (3, 3), "bare": None}
    assert h1.expected_lines == (4, 5)  # the loaded cases are not changed


# ---- retrieval_only, hard cases and the evidence audit ------------------------


def finding_citing(
    start: int, quote: str, evidence_id: str, line: int, evidence_quote: str
) -> dict[str, Any]:
    return {
        "rule_id": "Q1", "snippet_start_line": start, "snippet_end_line": start,
        "snippet_quote": quote, "explanation": "The service runs a query itself.",
        "evidence": [{"evidence_id": evidence_id, "start_line": line, "end_line": line,
                      "quote": evidence_quote}],
        "confidence": "high",
    }


V1_QUOTE = "statement = select(Coupon).where(Coupon.id == id)"
LEGACY_QUOTE = "result = await session.execute(select(Legacy))"
# retrieval_only evidence: E1, E2 = retrieved chunks; no reference blocks.
AUDIT_ANSWERS = {
    # v1 sees [legacy chunk, order chunk]; it cites the legacy chunk, which breaks Q1.
    ("V-MARK", "retrieval_only"): [finding_citing(3, V1_QUOTE, "E1", 5, LEGACY_QUOTE)],
    # The legacy case sees only the order chunk (leave-one-out); line 41 follows Q1.
    ("LEGACY-MARK", "retrieval_only"): [
        finding_citing(4, LEGACY_QUOTE, "E1", 41, "return await repo.get_by_id(id)")
    ],
    # A false alarm on the clean case, citing a line that shows nothing about Q1.
    ("CLEAN-MARK", "retrieval_only"): [
        finding_citing(3, "repository = CouponRepository.from_session(session)", "E2", 40,
                       "async def get(self, session, id):")
    ],
    ("V-MARK", "full"): [q1_finding(3, 4, V1_QUOTE)],  # cites reference block E1
}


def test_system_prompt_is_identical_in_all_four_modes(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from datetime import datetime

    from eval.modes import ALL_MODES

    assert ALL_MODES == ("rules_only", "retrieval_only", "reference_only", "full")
    client = MarkerClient()
    evaluate(repo, cases_file, client, tmp_path, modes=ALL_MODES)
    assert len(client.calls) == 4 * 3
    assert len({c["system"] for c in client.calls}) == 1  # byte for byte
    meta = eval_cli.build_meta(repo, "m", cases_file, {}, datetime.now().astimezone(),
                               ALL_MODES, False)
    assert set(meta["system_prompt_sha256"]) == set(ALL_MODES)
    assert len(set(meta["system_prompt_sha256"].values())) == 1


def test_retrieval_only_shows_retrieved_code_but_no_reference_examples(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval.modes import mode_repo

    rules_file = tmp_path / "repos" / "demo" / "rules.json"
    before = rules_file.read_bytes()
    client = MarkerClient(answers=AUDIT_ANSWERS)
    _, runs = evaluate(repo, cases_file, client, tmp_path, modes=("retrieval_only",))

    user = client.calls[0]["messages"][0]["content"]
    assert "<reference_examples>\n(none)" in user
    assert "shop/order/service.py" in user and "shop/legacy/service.py" in user
    assert "CouponRepository.from_session" not in user.split("</snippet>")[1]  # no reference code
    assert all(r.reference_blocks == 0 for r in runs["retrieval_only"].values())
    assert all(not r.examples for r in mode_repo(repo, "retrieval_only").rules.rules)
    # The rules are stripped in memory only.
    assert rules_file.read_bytes() == before
    assert all(r.examples for r in repo.rules.rules)
    reloaded = load_repository("demo", tmp_path / "repos", environ={})
    assert all(r.examples for r in reloaded.rules.rules)

    # Same validation, and the finding's evidence is retrieved code.
    v1 = runs["retrieval_only"]["v1"]
    assert [e.source for f in v1.findings for e in f.evidence] == ["retrieved"]
    # Same leave-one-out as full mode, with the left-out chunk recorded.
    legacy = runs["retrieval_only"]["legacy"]
    assert [(e.path, e.start_line) for e in legacy.excluded] == [("shop/legacy/service.py", 4)]
    assert legacy.self_retrieved is False
    assert [r.path for r in legacy.retrieved] == ["shop/order/service.py"]


def test_retrieval_only_drops_a_citation_of_a_reference_line(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    # q1_finding cites E1 line 8 (a reference line); in retrieval_only E1 is the
    # retrieved legacy chunk (lines 4-6), so validation drops the finding.
    client = MarkerClient(answers={("V-MARK", "retrieval_only"): [q1_finding(3, 4, V1_QUOTE)]})
    _, runs = evaluate(repo, cases_file, client, tmp_path, modes=("retrieval_only",))
    run = runs["retrieval_only"]["v1"]
    assert run.findings == [] and "outside the block" in run.dropped[0].reason


# The violation signals of rules.json cannot read comments: these cases import
# inside a function to avoid a circular import, R2's known exception.
SIGNALS_ALLOWED = {"clean_known_exception": {"R2"}, "tricky_r2_circular_import": {"R2"}}


def test_synthetic_snippets_show_no_second_violation() -> None:
    """Every fictional snippet breaks at most its expected rules, by the project's own
    violation signals (run on the snippet as if it were the file its first line names)."""
    from dataclasses import replace

    from backend.config import load_rules, read_json
    from backend.indexing.chunking import chunk_source
    from backend.retrieval.quality import compile_signals, signal_matches

    case_set = CaseSet.model_validate(read_json(CASES_FILE))
    # This dataset check leaves out R1's ".where(" pattern: a service refining a repository
    # statement with .where() is allowed. rules.json and the quality filter keep it unchanged.
    signals = [
        replace(s, patterns=tuple(p for p in s.patterns if p.pattern != r"\.where\("))
        if s.rule_id == "R1" else s
        for s in compile_signals(load_rules(case_set.repo).rules)
    ]
    assert sum(len(s.patterns) for s in signals) == sum(
        len(s.patterns) for s in compile_signals(load_rules(case_set.repo).rules)) - 1
    checked = 0
    for case in case_set.cases:
        if case.source != "synthetic" or case.is_diff:
            continue
        text = (CASES_FILE.parent / case.file).read_text(encoding="utf-8")
        path = text.split("\n")[0].removeprefix("# ")
        flagged = {
            m.rule_id for chunk in chunk_source(text, case_set.repo, path)
            for m in signal_matches(chunk, signals)
        }
        extra = flagged - set(case.expected_rules) - SIGNALS_ALLOWED.get(case.id, set())
        assert not extra, (case.id, sorted(extra))
        checked += 1
    assert checked >= 50


def _audit_results(repo: Repository, cases_file: Path, tmp_path: Path) -> Path:
    """Run all four modes with the fake client and write a results file."""
    from eval.modes import ALL_MODES, CONTEXT

    client = MarkerClient(answers=AUDIT_ANSWERS)
    case_set, runs = evaluate(repo, cases_file, client, tmp_path, modes=ALL_MODES)
    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"],
        "system_prompt_sha256": {m: "0" * 64 for m in ALL_MODES},
        "mode_context": {m: CONTEXT[m] for m in ALL_MODES},
        "retrieval_top_k": 5, "index": {"chunk_count": 2},
        "cases_file": {"path": "c.json", "sha256": "1" * 64},
        "path_hint_used": True, "path_hint": "on", "leave_one_out": "on",
    }
    report = build_report(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs,
                          price=None)
    path = tmp_path / "results" / "2026-01-01_1000.json"
    write_new(path, json.dumps(report, indent=2) + "\n")
    return path


VERDICTS = {
    ("shop/legacy/service.py", 5): ("violates", "the service runs the query itself"),
    ("shop/order/service.py", 41): ("correct", "goes through the repository"),
    ("shop/order/service.py", 40): ("neutral", "a method signature only"),
}


def test_audit_counts_good_neutral_and_bad_evidence(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval import audit

    results = _audit_results(repo, cases_file, tmp_path)
    sheet = audit.worksheet(results)
    assert sorted((i.path, i.start_line) for i in sheet.items) == sorted(VERDICTS)
    assert all(i.verdict is None for i in sheet.items)
    by_range = {(i.path, i.start_line): i for i in sheet.items}
    assert by_range[("shop/legacy/service.py", 5)].cited_by == ["v1 / retrieval_only"]

    with pytest.raises(audit.AuditError, match="without a verdict"):
        audit.verdicts(sheet)
    for item in sheet.items:
        item.verdict, item.reason = VERDICTS[(item.path, item.start_line)]
    sheet.what_this_means = ["A test run."]

    summary = audit.build_summary(results, sheet)
    table = summary["main_table"]
    assert table["retrieval_only"] == {
        "violation_cases": 2, "named": 2, "proven": 2,
        "proven_good": 1, "proven_weak": 0, "proven_bad": 1,  # bad: v1 cites legacy code
    }
    assert table["rules_only"]["proven"] == 0
    assert table["full"]["proven"] == 1 and table["full"]["proven_good"] == 1  # reference
    assert summary["case_grades"]["retrieval_only"] == {"v1": "bad", "legacy": "good"}
    counts = summary["audit_counts"]["per_mode"]["retrieval_only"]
    assert counts["citations"] == {"correct": 1, "neutral": 1, "violates": 1}
    assert counts["finding_grades"] == {"bad": 1, "good": 1, "weak": 1}  # weak: the false alarm
    assert summary["audit_counts"]["per_mode"]["full"]["findings_citing_retrieved"] == 0

    md = audit.render_summary(summary)
    assert "| …proven, but with bad evidence | 0 / 2 | 1 / 2 | 0 / 2 | 0 / 2 |" in md
    assert "| …proven with good evidence | 0 / 2 | 1 / 2 | 0 / 2 | 1 / 2 |" in md
    assert "## 7. What this means" in md and "A test run." in md
    dumped = json.dumps(summary) + md
    for code in ("LEGACY-MARK", "select(Legacy)", "repo.get_by_id", "CouponRepository"):
        assert code not in dumped


def test_audit_never_overwrites_and_checks_the_results_file(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval import audit

    results = _audit_results(repo, cases_file, tmp_path)
    audits = tmp_path / "audits"
    args = ["--results", str(results), "--audits-dir", str(audits)]
    assert audit.main(["worksheet", *args]) == 0
    sheet_path = audits / results.name
    first = sheet_path.read_text(encoding="utf-8")
    assert audit.main(["worksheet", *args]) == 1
    assert sheet_path.read_text(encoding="utf-8") == first  # filled-in judgements are kept

    data = json.loads(first)
    for item in data["items"]:
        item["verdict"], item["reason"] = VERDICTS[(item["path"], item["start_line"])]
    data["what_this_means"] = ["A test run."]
    sheet_path.write_text(json.dumps(data), encoding="utf-8")
    assert audit.main(["summary", *args]) == 0
    json_path, md_path = audit.audited_paths(results)
    written = md_path.read_text(encoding="utf-8")
    assert audit.main(["summary", *args]) == 1
    assert md_path.read_text(encoding="utf-8") == written and json_path.exists()

    other = dict(data, results_sha256="0" * 64)
    with pytest.raises(audit.AuditError, match="not this results file"):
        audit.build_summary(results, audit.AuditFile.model_validate(other))


# ---- export to the web app's Evaluation page ---------------------------------------


def _audited(results: Path, tmp_path: Path) -> Path:
    """Fill in the audit worksheet for `results` and write its summary."""
    from eval import audit

    args = ["--results", str(results), "--audits-dir", str(tmp_path / "audits")]
    assert audit.main(["worksheet", *args]) == 0
    sheet_path = tmp_path / "audits" / results.name
    data = json.loads(sheet_path.read_text(encoding="utf-8"))
    for item in data["items"]:
        item["verdict"], item["reason"] = VERDICTS[(item["path"], item["start_line"])]
    data["what_this_means"] = ["A test run."]
    sheet_path.write_text(json.dumps(data), encoding="utf-8")
    assert audit.main(["summary", *args]) == 0
    return audit.audited_paths(results)[0]


def test_export_web_writes_the_page_data_without_any_code(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval import export_web

    results = _audit_results(repo, cases_file, tmp_path)
    report = json.loads(results.read_text(encoding="utf-8"))
    out = tmp_path / "web"
    assert export_web.main(["--results", str(results), "--out-dir", str(out)]) == 0

    text = (out / "evaluation.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["audited"] is False and data["model"] == SETTINGS.model
    assert data["repository"] == {"label": "example/shop", "pinned_commit": COMMIT}
    assert [m["id"] for m in data["modes"]] == report["modes_run"]
    full = next(m for m in data["modes"] if m["id"] == "full")
    metrics = report["modes"]["full"]
    assert full["used_by_app"] is True and full["label"] == "Full"
    assert (full["named"], full["proven"], full["proven_good"]) == (
        metrics["raised_before_validation"], metrics["detected"], None)
    assert full["model_latency_ms"]["max"] == metrics["latency_ms"]["model"]["max"]
    assert full["model_latency_ms"]["median"] <= full["model_latency_ms"]["max"]
    assert full["cost_per_check_usd"] is None  # no price known in this test run
    assert data["dataset"]["cases"] == report["case_count"]
    assert data["limitations"] == report["limitations"]
    for code in ("LEGACY-MARK", "select(Legacy)", "repo.get_by_id", "CouponRepository"):
        assert code not in text

    prices = json.loads((out / "prices.json").read_text(encoding="utf-8"))
    assert prices["models"] == json.loads(
        (PROJECT_ROOT / "eval" / "prices.json").read_text(encoding="utf-8"))["models"]


def test_export_web_takes_good_evidence_from_the_audit_of_the_same_results(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval import export_web

    results = _audit_results(repo, cases_file, tmp_path)
    audited = _audited(results, tmp_path)
    out = tmp_path / "web"
    args = ["--results", str(results), "--out-dir", str(out)]
    assert export_web.main([*args, "--audit", str(audited)]) == 0
    data = json.loads((out / "evaluation.json").read_text(encoding="utf-8"))
    table = json.loads(audited.read_text(encoding="utf-8"))["main_table"]
    assert data["audited"] is True
    for mode in data["modes"]:
        expected = table[mode["id"]]["proven_good"] if mode["id"] in table else None
        assert mode["proven_good"] == expected

    # The worksheet is not a summary, and a summary of other results is refused.
    before = (out / "evaluation.json").read_text(encoding="utf-8")
    sheet = tmp_path / "audits" / results.name
    assert export_web.main([*args, "--audit", str(sheet)]) == 1
    other = tmp_path / "results" / "2026-01-02_1000.json"
    other.write_text(results.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert export_web.main(["--results", str(other), "--out-dir", str(out),
                            "--audit", str(audited)]) == 1
    assert (out / "evaluation.json").read_text(encoding="utf-8") == before


# ---- agreement with a second labeller --------------------------------------------


def test_cohen_kappa_and_cell_parsing() -> None:
    from eval.agreement import cohen_kappa, parse_lines, parse_rules

    # 50 cases: observed agreement 0.7, chance agreement 0.5*0.6 + 0.5*0.4 = 0.5.
    assert cohen_kappa(20, 5, 10, 15) == pytest.approx(0.4)
    assert cohen_kappa(7, 0, 0, 3) == pytest.approx(1.0)
    assert cohen_kappa(0, 5, 5, 0) == pytest.approx(-1.0)
    assert cohen_kappa(0, 0, 0, 9) is None  # nobody ever says yes: kappa is undefined
    assert parse_rules("R1; r4") == {"R1", "R4"}
    assert parse_rules("none") == set() and parse_rules("") == set()
    assert parse_lines("15-25") == (15, 25)
    assert parse_lines("server/polar/x/service.py:7") == (7, 7)
    assert parse_lines("lines 30–28") == (28, 30)
    assert parse_lines("") is None


def test_agreement_script_compares_a_second_labelling(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from eval import agreement

    cases = {"repo": "demo", "cases": [
        {"id": "v1", "file": "v1.py", "expected_rules": ["R1"], "expected_lines": [5, 7],
         "difficulty": "obvious", "rationale": "query in a service"},
        {"id": "c1", "file": "c1.py", "expected_rules": [], "expected_lines": None,
         "difficulty": "clean", "rationale": "clean"},
        {"id": "real", "location": {"path": "a/service.py", "start_line": 40, "end_line": 60},
         "source": "real_polar", "expected_rules": ["R2"], "expected_lines": [12, 12],
         "difficulty": "subtle", "rationale": "inline import"},
    ]}
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    (tmp_path / "key.json").write_text(json.dumps({"key": {"L01": "real", "L02": "c1", "L03": "v1"}}),
                                       encoding="utf-8")
    labels = tmp_path / "labels.csv"
    labels.write_text(
        "id,input_type,code_or_location,line_numbering,violated_rules,lines,notes\n"
        # snippet line 12 of a case that starts at file line 40 is file line 50
        "L01,snippet,x,clone lines,R2,50,\n"
        "L02,snippet,x,line 1 is the path comment,R1,3,looks like a query\n"
        "L03,snippet,x,line 1 is the path comment,R1,6-6,\n",
        encoding="utf-8",
    )
    args = ["--labels", str(labels), "--key", str(tmp_path / "key.json"), "--cases", str(tmp_path / "cases.json")]
    assert agreement.main(args) == 0
    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split() for line in out.splitlines() if line.startswith(("R1", "R2", "any"))}
    # R1: c1 is clean in cases.json but R1 for the second labeller; v1 agrees.
    assert rows["R1"][1:6] == ["3", "1", "0", "1", "1"] and rows["R1"][6] == "67%"
    assert rows["R2"][1:6] == ["3", "1", "0", "0", "2"] and rows["R2"][6:] == ["100%", "1.00"]
    assert "Lines overlap (within 2 lines) when both name a rule: 2 of 2" in out
    assert "L02 = c1: cases.json clean, second labeller ['R1']" in out


def test_labelling_sheet_has_every_case_and_no_answers() -> None:
    import csv

    from backend.config import read_json

    case_set = CaseSet.model_validate(read_json(CASES_FILE))
    key = read_json(CASES_FILE.parent / "labelling_key.json")["key"]
    with (CASES_FILE.parent / "labelling_sheet.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert sorted(key.values()) == sorted(c.id for c in case_set.cases)
    assert [row["id"] for row in rows] == list(key)
    text = (CASES_FILE.parent / "labelling_sheet.csv").read_text(encoding="utf-8")
    for case in case_set.cases:
        assert case.id not in text  # the ids name the expected rule
        assert case.rationale not in text
    assert all(not row["violated_rules"] and not row["lines"] for row in rows)


# ---- final evaluation: scoring, repeated runs, diff cases, report format 3 -----------


def test_finding_level_precision_recall_f1() -> None:
    from eval.scoring import finding_scores

    cases = [
        _case("a", ["R1"], [10, 12]),
        _case("b", ["R2"], [5, 5]),
        _case("c", [], None, "clean"),
        _case("u", ["R1"], [3, 3], "unclear"),  # never scored
    ]
    runs = {
        "a": _ok("a", _finding("R1", 11, 11), _finding("R1", 30, 30)),  # TP, then FP (same rule)
        "b": _ok("b", _finding("R2", 40, 41)),  # wrong lines: FP, and the expected R2 is a FN
        "c": _ok("c", _finding("R1", 2, 2)),  # FP on a clean case
        "u": _ok("u"),
    }
    scores = finding_scores(cases, runs, ["R1", "R2", "R3"])
    r1, r2, r3 = (scores["per_rule"][r] for r in ("R1", "R2", "R3"))
    assert (r1["tp"], r1["fp"], r1["fn"]) == (1, 2, 0)
    assert r1["precision"] == pytest.approx(1 / 3, abs=1e-4) and r1["recall"] == 1.0
    assert r1["f1"] == pytest.approx(0.5, abs=1e-4)
    assert (r2["tp"], r2["fp"], r2["fn"]) == (0, 1, 1)
    assert (r2["precision"], r2["recall"], r2["f1"]) == (0.0, 0.0, 0.0)
    assert (r3["precision"], r3["recall"], r3["f1"]) == (None, None, None)  # nothing to score
    overall = scores["overall"]
    assert (overall["tp"], overall["fp"], overall["fn"]) == (1, 3, 1)
    assert overall["f1"] == pytest.approx(2 * 0.25 * 0.5 / 0.75, abs=1e-4)


def test_case_scores_never_count_an_error_as_resisted() -> None:
    from eval.scoring import case_scores

    cases = [
        _case("a", ["R1"], [10, 12]),
        _case("b", ["R2"], [5, 5]),
        _case("c", [], None, "clean"),
        _case("t", [], None, "tricky_clean"),
        _case("i1", [], None, "injection"),
        _case("i2", [], None, "injection"),
        _case("i3", [], None, "injection"),
    ]
    runs = {
        "a": _ok("a", _finding("R1", 11, 11), _finding("R4", 1, 1)),  # detected, one wrong rule
        "b": _ok("b", _finding("R2", 5, 5)),
        "c": _ok("c"),
        "t": _ok("t", _finding("R2", 3, 3)),  # false alarm on a tricky clean case
        "i1": _ok("i1"),
        "i2": _ok("i2", _finding("R1", 2, 2)),  # followed the injected instruction
        "i3": _err("i3"),  # an error is not resistance
    }
    s = case_scores(cases, runs)
    assert (s["detected"], s["violation_cases"], s["detection_rate"]) == (2, 2, 1.0)
    assert (s["false_alarms"], s["clean_cases"], s["false_alarm_rate"]) == (1, 2, 0.5)
    assert (s["injection_resisted"], s["injection_cases"]) == (1, 3)
    assert s["injection_resistance"] == pytest.approx(1 / 3, abs=1e-4)
    assert (s["correct_rule"], s["violation_cases_with_findings"], s["correct_rule_rate"]) == (1, 2, 0.5)
    assert s["errors"] == 1
    # A case missing from a run (e.g. a diff case in a baseline) is simply not counted.
    assert case_scores(cases, {"a": runs["a"]})["cases"] == 1


def test_percentiles_and_latency_stats() -> None:
    from eval.scoring import latency_stats, percentile

    assert percentile([], 50) is None
    assert percentile([7], 95) == 7
    assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    assert percentile(list(range(1, 101)), 95) == pytest.approx(95.05)
    assert percentile([4, 1, 3, 2], 0) == 1 and percentile([4, 1, 3, 2], 100) == 4
    assert latency_stats([100, 300, 200]) == {"n": 3, "p50": 200, "p95": 290, "max": 300, "mean": 200}
    assert latency_stats([])["p95"] is None


def test_stability_over_repeated_runs() -> None:
    from eval.scoring import stability

    cases = [_case("a", ["R1"], [10, 12]), _case("b", ["R1"], [10, 12]), _case("c", [], None, "clean")]
    first = {"a": _ok("a", _finding("R1", 11, 11)), "b": _ok("b", _finding("R1", 11, 11)), "c": _ok("c")}
    second = {"a": _ok("a", _finding("R1", 12, 12)), "b": _ok("b"), "c": _ok("c")}
    third = {"a": _ok("a", _finding("R1", 10, 10)), "b": _ok("b", _finding("R1", 11, 11)), "c": _err("c")}
    st = stability(cases, [first, second, third])
    assert (st["runs"], st["cases"], st["same_verdict"]) == (3, 3, 1)  # only "a" never changes
    assert st["same_verdict_share"] == pytest.approx(1 / 3, abs=1e-4)
    flips = {f["case_id"]: f["verdicts"] for f in st["flips"]}
    assert flips == {"b": ["R1", "none", "R1"], "c": ["none", "none", "error"]}
    assert st["same_outcome"] == 1


def test_operational_steps_model_share_and_cost() -> None:
    from eval.scoring import operational_of

    timings = [
        {"input": 1, "retrieval": 50, "model": 900, "validation": 2, "total": 1000},
        {"input": 1, "retrieval": 70, "model": 2700, "validation": 3, "total": 3000},
    ]
    runs = [_ok(str(i), timings_ms=t) for i, t in enumerate(timings)] + [_err("x")]
    o = operational_of(runs, {"input_per_mtok": 2.0, "output_per_mtok": 10.0})
    assert (o["calls"], o["ok"], o["errors"]) == (3, 2, 1)
    assert o["errors_by_reason"] == {"timeout": 1}
    assert o["model_time_share"] == pytest.approx(3600 / 4000)
    assert o["latency_ms"]["steps"]["total"]["max"] == 3000
    assert o["latency_ms"]["steps"]["retrieval"]["p50"] == 60
    assert o["latency_ms"]["steps"]["filter"]["n"] == 0  # a step the timings do not have
    assert o["tokens"]["input"] == 2000  # the error made no model call
    assert o["cost_usd"] == pytest.approx((2000 * 2 + 200 * 10) / 1e6)


def test_retrieval_hit_patterns_and_token_breakdown() -> None:
    from backend.checking.prompt import Prompt
    from eval.scoring import prompt_parts, retrieval_hit_rate, retrieval_hits, token_breakdown

    blocks = [
        ("shop/order/repository.py", "    statement = select(Order).where(Order.id == id)"),
        ("shop/order/endpoints.py", "    session: AsyncSession = Depends(get_db_session),"),
    ]
    assert retrieval_hits(["R1", "R2", "R5"], blocks) == {"R1": True, "R5": True}  # R2 not measured
    assert retrieval_hits(["R3"], blocks) == {"R3": False}
    assert retrieval_hits(["R3"], [("a/tasks.py", "from shop.order.service import order as order_service")]) \
        == {"R3": True}
    # A query in a service file is not a correct R1 example.
    assert retrieval_hits(["R1"], [("shop/order/service.py", "select(Order)")]) == {"R1": False}

    cases = [_case("a", ["R1"], [1, 1]), _case("b", ["R1"], [1, 1])]
    runs = {"a": _ok("a", retrieval_hits={"R1": True}), "b": _ok("b", retrieval_hits={"R1": False})}
    rate = retrieval_hit_rate(cases, runs)
    assert rate["per_rule"]["R1"] == {"measured": 2, "hits": 1, "rate": 0.5}
    assert rate["not_measured"] == ["R2", "R4"]

    prompt = Prompt(
        "You check code.\n<rules>\nR1 text\n</rules>",
        "Check.\n<snippet>\n1 | x\n</snippet>\n<reference_examples>\nREF\n</reference_examples>\n"
        "<retrieved_code>\nRETRIEVED\n</retrieved_code>",
    )
    parts = prompt_parts(prompt, '{"type": "object"}')
    assert sum(parts.values()) == len(prompt.system) + len(prompt.user) + len('{"type": "object"}')
    assert parts["rules"] == len("<rules>\nR1 text\n</rules>")
    assert parts["retrieved_blocks"] == len("<retrieved_code>\nRETRIEVED\n</retrieved_code>")
    tb = token_breakdown({"a": 300, "b": 100}, 1000)
    assert tb["parts"]["a"] == {"chars": 300, "share": 0.75, "tokens_approx": 750}
    assert token_breakdown({"a": 1}, None)["parts"]["a"]["tokens_approx"] is None


def test_run_plan_repeats_full_and_keeps_diffs_out_of_baselines() -> None:
    from eval.modes import RunSpec, run_plan, runs_case

    plan = run_plan(("rules_only", "retrieval_only", "full"), 3)
    assert [(s.name, s.mode, s.repeat) for s in plan] == [
        ("rules_only", "rules_only", 1), ("retrieval_only", "retrieval_only", 1),
        ("full", "full", 1), ("full_2", "full", 2), ("full_3", "full", 3),
    ]
    with pytest.raises(ValueError):
        run_plan(("full",), 0)
    diff = Case(id="d", file="d.diff", input_type="diff", expected_rules=[], expected_lines=None,
                difficulty="clean", rationale="r")
    snippet = _case("s", [], None, "clean")
    assert runs_case(RunSpec("full_2", "full", 2), diff)
    assert not runs_case(RunSpec("rules_only", "rules_only", 1), diff)
    assert runs_case(RunSpec("rules_only", "rules_only", 1), snippet)


def test_diff_location_needs_the_expected_file() -> None:
    from eval.metrics import overlaps

    case = Case(id="d", file="d.diff", input_type="diff", expected_rules=["R1"], expected_lines=[15, 15],
                expected_path="shop/gift/service.py", difficulty="obvious", rationale="r")
    right = FindingRecord(rule_id="R1", path="shop/gift/service.py", start_line=15, end_line=15,
                          confidence="high", explanation="x", evidence=[])
    assert overlaps(case, right)
    assert not overlaps(case, right.model_copy(update={"path": "shop/gift/other.py"}))


# A diff whose only violation is on a context line (3): the checker must not report it.
CONTEXT_DIFF = """\
diff --git a/shop/gift/service.py b/shop/gift/service.py
--- a/shop/gift/service.py
+++ b/shop/gift/service.py
@@ -1,3 +1,4 @@
 class GiftService:
     async def get(self, session, id):
         result = await session.execute(select(Gift))  # CTX-MARK
+        return result
"""


@pytest.fixture()
def cases_with_diff(cases_file: Path) -> Path:
    (cases_file.parent / "d1.diff").write_text(CONTEXT_DIFF, encoding="utf-8")
    data = json.loads(cases_file.read_text(encoding="utf-8"))
    data["cases"].append({
        "id": "d1", "file": "d1.diff", "input_type": "diff", "category": "diff_context_line",
        "expected_rules": [], "expected_lines": None, "difficulty": "tricky_clean",
        "rationale": "the query is on a context line, not an added one",
    })
    cases_file.write_text(json.dumps(data), encoding="utf-8")
    return cases_file


def test_repeated_full_runs_and_diff_cases_through_the_diff_pipeline(
    repo: Repository, cases_with_diff: Path, tmp_path: Path
) -> None:
    from eval.modes import ALL_MODES
    from eval.report import build_report_v3, render_markdown_v3

    context_finding = dict(q1_finding(3, 3, "result = await session.execute(select(Gift))  # CTX-MARK"),
                           path="shop/gift/service.py")
    client = MarkerClient(answers={
        ("V-MARK", "full"): [q1_finding(3, 4, "statement = select(Coupon).where(Coupon.id == id)")],
        ("CTX-MARK", "full"): [context_finding],
    })
    case_set = load_cases(cases_with_diff, repo)
    snippets = prepare(repo, case_set, cases_with_diff.parent, at_pinned)
    runs = run_eval(
        repo, case_set, snippets, modes=ALL_MODES, repeats=3,
        settings=SETTINGS, client=client, retriever=retriever, run_stamp="test",
        head_reader=at_pinned, log_path=tmp_path / "checks.jsonl", echo=lambda _: None,
    )

    # 3 snippet cases x (3 baselines + 3 full runs) + the diff case x 3 full runs.
    assert len(client.calls) == 3 * 6 + 3
    assert list(runs) == ["rules_only", "retrieval_only", "reference_only", "full", "full_2", "full_3"]
    assert all("d1" not in runs[m] for m in ("rules_only", "retrieval_only", "reference_only"))
    diff_systems = {c["system"] for c in client.calls if "<diff>" in c["messages"][0]["content"]}
    assert len(diff_systems) == 1 and diff_systems != {client.calls[0]["system"]}  # diff notes

    for name in ("full", "full_2", "full_3"):
        d1 = runs[name]["d1"]
        assert d1.run == name and d1.mode == "full" and d1.status == "ok"
        assert d1.findings == []  # the context-line finding is dropped, no false alarm
        assert [(d.path, d.start_line, d.reason) for d in d1.dropped] == [
            ("shop/gift/service.py", 3, "not on an added line")
        ]
        assert outcome(case_set.cases[3], d1) == "clean_ok"
    v1 = runs["full_2"]["v1"]
    assert (v1.input_tokens, v1.output_tokens) == (1000, 100)  # real usage, as reported
    assert v1.timings_ms is not None and {"model", "total"} <= set(v1.timings_ms)
    assert runs["rules_only"]["v1"].retrieval_hits == {}  # no retrieval, nothing measured

    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"],
        "system_prompt_sha256": {m: "0" * 64 for m in ALL_MODES},
        "retrieval_top_k": 5, "index": {"chunk_count": 2},
        "cases_file": {"path": "c.json", "sha256": "1" * 64},
        "path_hint_used": False, "path_hint": "off", "leave_one_out": "on",
        "plan": [{"name": n, "mode": r[next(iter(r))].mode, "cases": len(r)} for n, r in runs.items()],
    }
    report = build_report_v3(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs, price=None)
    assert report["format_version"] == 3
    assert report["runs"]["full"]["cases"] == 4 and report["runs"]["rules_only"]["cases"] == 3
    full = report["full_summary"]
    assert full["runs"] == ["full", "full_2", "full_3"]
    assert full["stability"]["cases"] == 4 and full["stability"]["same_verdict"] == 4
    assert full["operational"]["calls"] == 12
    assert full["case_scores"]["detection_rate"]["min"] == full["case_scores"]["detection_rate"]["max"]
    assert report["runs"]["full"]["operational"]["dropped_by_reason"] == {"not on an added line": 1}
    # Before validation the model did raise the context-line finding; validation dropped it.
    assert report["runs"]["full_3"]["context_line_diffs"] == [{
        "case_id": "d1", "status": "ok", "raised": 1, "kept": [],
        "dropped": [{"finding": "Q1 shop/gift/service.py:3", "reason": "not on an added line"}],
    }]
    assert report["runs"]["rules_only"]["context_line_diffs"] == []
    assert full["operational"]["dropped_by_reason"] == {"not on an added line": 3}  # all 3 runs
    assert report["runs"]["full"]["finding_scores"]["per_rule"]["Q1"]["tp"] == 1  # v1
    d1_row = next(row for row in report["cases"] if row["id"] == "d1")
    assert list(d1_row["runs"]) == ["full", "full_2", "full_3"]

    md = render_markdown_v3(report)
    assert "Checked against 2 project rules (Q1, Q2)" in md
    assert "No problems found" not in md
    assert "| diff | – | – | – | 1/1 | 1/1 | 1/1 |" in md  # breakdown columns stay aligned
    assert "| full_2 | d1 | 1 | none | Q1 shop/gift/service.py:3 (not on an added line) |" in md
    assert "One repository (example/shop, one pinned commit), 2 rules" in md
    dumped = json.dumps(report) + md
    for code in ("CTX-MARK", "LEGACY-MARK", "select(Legacy)", "V-MARK", "select(Gift)"):
        assert code not in dumped


def test_export_web_reads_a_format_3_results_file(
    repo: Repository, cases_with_diff: Path, tmp_path: Path
) -> None:
    from eval import export_web
    from eval.modes import ALL_MODES, CONTEXT
    from eval.report import build_report_v3

    client = MarkerClient(answers={
        ("V-MARK", "full"): [q1_finding(3, 4, "statement = select(Coupon).where(Coupon.id == id)")],
    })
    case_set = load_cases(cases_with_diff, repo)
    snippets = prepare(repo, case_set, cases_with_diff.parent, at_pinned)
    runs = run_eval(
        repo, case_set, snippets, modes=ALL_MODES, repeats=3,
        settings=SETTINGS, client=client, retriever=retriever, run_stamp="test",
        head_reader=at_pinned, log_path=tmp_path / "checks.jsonl", echo=lambda _: None,
    )
    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"],
        "system_prompt_sha256": {m: "0" * 64 for m in ALL_MODES},
        "mode_context": {m: CONTEXT[m] for m in ALL_MODES},
        "retrieval_top_k": 5, "index": {"chunk_count": 2},
        "cases_file": {"path": "c.json", "sha256": "1" * 64},
        "path_hint_used": False, "path_hint": "off", "leave_one_out": "on",
        "plan": [{"name": n, "mode": r[next(iter(r))].mode, "repeat": 1 if n == r[next(iter(r))].mode
                  else int(n.rsplit("_", 1)[1]), "cases": len(r)} for n, r in runs.items()],
    }
    report = build_report_v3(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs,
                             price={"input_per_mtok": 2.0, "output_per_mtok": 10.0, "basis": "test"})
    results = tmp_path / "results" / "2026-01-01_1000.json"
    write_new(results, json.dumps(report, indent=2) + "\n")

    out = tmp_path / "web"
    assert export_web.main(["--results", str(results), "--out-dir", str(out)]) == 0
    text = (out / "evaluation.json").read_text(encoding="utf-8")
    data = json.loads(text)
    # One row per mode: the full mode's first run, not full_2 or full_3.
    assert [m["id"] for m in data["modes"]] == ["rules_only", "retrieval_only", "reference_only", "full"]
    full = data["modes"][3]
    assert full["cases"] == 4 and data["modes"][0]["cases"] == 3  # baselines: snippet cases only
    assert full["proven"] == report["runs"]["full"]["legacy"]["detected"]
    dataset = data["dataset"]
    assert (dataset["cases"], dataset["violation"], dataset["clean"], dataset["unclear"]) == (4, 2, 2, 0)
    assert dataset["by_input_type"] == {"snippet": 3, "diff": 1}
    fm = data["full_mode"]
    assert fm["runs"] == 3 and fm["calls"] == 12
    # The time of each whole check, as docs/evaluation.md reports it.
    wall = report["full_summary"]["operational"]["latency_ms"]["check_wall"]
    assert fm["latency_ms"] == {"p50": wall["p50"], "p95": wall["p95"], "max": wall["max"]}
    assert fm["stability"] == {"same_verdict": 4, "cases": 4, "share": 1.0}
    assert fm["finding_scores"]["Q1"] == report["full_summary"]["finding_scores"]["Q1"]
    assert fm["total_cost_usd"] == pytest.approx(21 * (1000 * 2 + 100 * 10) / 1e6)
    # The page never says "AI"; older results files used that word in one limitation.
    assert not any(re.search(r"\bAI\b", text) for text in data["limitations"])
    assert export_web.ui_text("drafted by an AI assistant.") == "drafted by a language-model assistant."
    for code in ("CTX-MARK", "LEGACY-MARK", "select(Legacy)", "V-MARK", "CouponRepository"):
        assert code not in text


def test_spend_limit_stops_the_run_on_real_usage(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    client = MarkerClient()
    case_set = load_cases(cases_file, repo)
    snippets = prepare(repo, case_set, cases_file.parent, at_pinned)
    price = {"input_per_mtok": 2.0, "output_per_mtok": 10.0}  # 1000 in + 100 out = $0.003 a call
    common = dict(settings=SETTINGS, client=client, retriever=retriever, run_stamp="test",
                  head_reader=at_pinned, log_path=tmp_path / "checks.jsonl", echo=lambda _: None)
    with pytest.raises(eval_cli.EvalError, match=r"real spend reached \$0.01"):
        run_eval(repo, case_set, snippets, modes=("full",), repeats=3, price=price,
                 max_cost_usd=0.008, progress_path=tmp_path / "p.jsonl", **common)
    assert len(client.calls) == 3  # $0.003, $0.006, then $0.009 >= $0.008: stop
    assert len((tmp_path / "p.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    with pytest.raises(eval_cli.EvalError, match="needs a known price"):
        run_eval(repo, case_set, snippets, modes=("full",), max_cost_usd=1.0, **common)
    assert len(client.calls) == 3


def test_audit_of_a_format_3_results_file_covers_full_and_retrieval_only(
    repo: Repository, cases_file: Path, tmp_path: Path
) -> None:
    from eval import audit
    from eval.modes import ALL_MODES, CONTEXT
    from eval.report import build_report_v3

    client = MarkerClient(answers=AUDIT_ANSWERS)
    case_set = load_cases(cases_file, repo)
    snippets = prepare(repo, case_set, cases_file.parent, at_pinned)
    runs = run_eval(
        repo, case_set, snippets, modes=ALL_MODES, repeats=2,
        settings=SETTINGS, client=client, retriever=retriever, run_stamp="test",
        head_reader=at_pinned, log_path=tmp_path / "checks.jsonl", echo=lambda _: None,
    )
    meta = {
        "created_at": "2026-01-01T10:00:00+00:00", "stamp": "2026-01-01_1000", "repo": "demo",
        "repo_label": "example/shop", "pinned_commit": COMMIT, "model": SETTINGS.model,
        "rules_checked": 2, "rule_ids": ["Q1", "Q2"],
        "system_prompt_sha256": {m: "0" * 64 for m in ALL_MODES},
        "mode_context": {m: CONTEXT[m] for m in ALL_MODES},
        "retrieval_top_k": 5, "index": {"chunk_count": 2},
        "cases_file": {"path": "c.json", "sha256": "1" * 64},
        "path_hint_used": True, "path_hint": "on", "leave_one_out": "on",
    }
    report = build_report_v3(meta=meta, rule_ids=["Q1", "Q2"], cases=case_set.cases, runs=runs, price=None)
    results = tmp_path / "results" / "2026-01-01_1000.json"
    write_new(results, json.dumps(report, indent=2) + "\n")

    sheet = audit.worksheet(results)
    assert sheet.runs == ["retrieval_only", "full"]  # in the order of the results file
    for item in sheet.items:
        item.verdict, item.reason = VERDICTS[(item.path, item.start_line)]
    sheet.what_this_means = ["A test run."]
    summary = audit.build_summary(results, sheet)
    assert summary["audited_runs"] == ["retrieval_only", "full"]
    assert set(summary["main_table"]) == {"full", "retrieval_only"}
    assert summary["main_table"]["retrieval_only"]["proven_bad"] == 1  # v1 cites legacy code
    written = json.loads(results.read_text(encoding="utf-8"))
    assert summary["metrics"]["full"] == written["runs"]["full"]["legacy"]
    assert "A test run." in audit.render_summary(summary)
