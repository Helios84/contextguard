"""Tests for the mini evaluation in eval/.

No test calls the real API: a fake client answers from markers in the
snippet. A tiny fictional repository is built in a temporary folder, so the
real target clone is never touched.
"""

from __future__ import annotations

import json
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
        snippet = user.split("<snippet>")[1].split("</snippet>")[0]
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
    """The real cases file: schema, rule ids, snippet files, and no stored code."""
    from backend.config import read_json

    case_set = CaseSet.model_validate(read_json(CASES_FILE))
    rule_ids = {r.id for r in load_rules(case_set.repo).rules}
    difficulties = [c.difficulty for c in case_set.cases]
    assert difficulties.count("injection") >= 1 and difficulties.count("clean") >= 3
    for case in case_set.cases:
        assert set(case.expected_rules) <= rule_ids
        if case.file is not None:
            text = (CASES_FILE.parent / case.file).read_text(encoding="utf-8")
            assert len(prepare_snippet(text)) >= (case.expected_lines or (1, 1))[1]
            assert PATH_HINT.match(text.split("\n")[0]), case.file
        else:
            assert case.source is not None  # location only; the schema forbids code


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
    assert report["cases"][2]["source"] == {"path": "shop/legacy/service.py", "start_line": 3,
                                            "end_line": 6}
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


def test_hard_cases_load_and_break_exactly_one_rule() -> None:
    """The four hard cases: valid expected lines, and no accidental second violation."""
    import re

    from backend.config import read_json
    from eval.dataset import without_path_hint

    case_set = CaseSet.model_validate(read_json(CASES_FILE))
    hard = {c.id: c for c in case_set.cases if c.difficulty == "hard"}
    assert sorted(hard) == ["hard_r1", "hard_r2", "hard_r4", "hard_r5"]
    shifted = {c.id: c.expected_lines for c in without_path_hint(case_set).cases}
    marker = {"R1": "session.execute", "R2": "import ", "R4": '_id": ', "R5": "async with "}
    # A rough sign of each rule being broken, to check that the other rules stay clean.
    breaks = {
        "R1": lambda line: "session.execute" in line or "select(" in line,
        "R2": lambda line: line.startswith((" ", "\t"))
        and line.strip().startswith(("import ", "from ")),
        "R3": lambda line: bool(re.match(r"from \S+\.service import \w+$", line)),
        "R4": lambda line: bool(re.search(r"\b\w+_id\s*=\s*\w+\.id\b|_id\": \w+\.id", line)),
        "R5": lambda line: "async with" in line or "sessionmaker(" in line,
    }
    for case in hard.values():
        assert case.file is not None and case.note
        lines = prepare_snippet((CASES_FILE.parent / case.file).read_text(encoding="utf-8"))
        assert 10 <= len(lines) <= 30, case.id
        assert PATH_HINT.match(lines[0]), case.id
        assert len(case.expected_rules) == 1
        (rule,) = case.expected_rules
        first, last = case.expected_lines
        assert 2 <= first <= last <= len(lines)
        assert any(marker[rule] in line for line in lines[first - 1 : last]), case.id
        # Without the path hint, the shifted lines still point at the same code.
        no_hint, (first, last) = lines[1:], shifted[case.id]
        assert any(marker[rule] in line for line in no_hint[first - 1 : last]), case.id
        for other, broken in breaks.items():
            if other != rule:
                assert not any(broken(line) for line in lines), (case.id, other)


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
