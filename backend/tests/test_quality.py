"""Tests for the evidence quality filter (backend.retrieval.quality).

The signals of the real repos/*/rules.json are tested on small fictional
chunks; the real target clone is never read. Checks use the fake client
from test_checking, so no test calls the API.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from backend.checking.report import format_json, format_text
from backend.config import Repository, Rule, ViolationSignals, load_rules
from backend.indexing.chunking import Chunk
from backend.indexing.store import Hit
from backend.retrieval.quality import (
    CANDIDATES,
    QualityFilter,
    check_references,
    compile_signals,
    filter_hits,
    index_report,
    signal_matches,
)
from backend.tests.test_api import Env
from backend.tests.test_checking import (  # noqa: F401  (repo is a fixture)
    RETRIEVED,
    FakeClient,
    good_finding,
    repo,
    response,
    run,
)
from backend.validate_config import validate_repository


def chunk(path: str, text: str, kind: str = "method", start: int = 10, name: str = "f") -> Chunk:
    end = start + text.count("\n")
    return Chunk(repo="demo", path=path, start_line=start, end_line=end, kind=kind, name=name,
                 text=text)


# ---- the real rules.json signals, on fictional code ------------------------------

POLAR_SIGNALS = compile_signals(load_rules("polar").rules)

# (rule, violating chunk, clean chunk). Each clean chunk is close to its
# violation on purpose, to show the signal is narrow.
SIGNAL_CASES = [
    ("R1",
     chunk("server/shop/coupon/service.py",
           "    async def get(self, session, id):\n"
           "        statement = select(Coupon).where(Coupon.id == id)\n"
           "        return await session.execute(statement)"),
     chunk("server/shop/coupon/repository.py",
           "    async def get(self, id):\n"
           "        statement = select(Coupon).where(Coupon.id == id)\n"
           "        return await self.get_one_or_none(statement)")),
    ("R1",
     chunk("server/shop/coupon/endpoints.py",
           "async def stats(session):\n"
           "    return await session.execute(text(\"SELECT count(*) FROM coupons\"))",
           kind="function"),
     chunk("server/shop/coupon/endpoints.py",
           "async def stats(session):\n"
           "    return await coupon_service.count(session)",
           kind="function")),
    ("R1",
     chunk("server/shop/coupon/service.py",
           "    async def expire(self, session):\n"
           "        await session.execute(update(Coupon).values(active=False))"),
     chunk("server/shop/coupon/service.py",
           "    async def expire(self, session, data: dict):\n"
           "        data.update(active=False)\n"
           "        await self.repository.expire_all(data)")),
    ("R2",
     chunk("server/shop/coupon/service.py",
           "    async def export(self, rows):\n"
           "        import csv\n"
           "        return csv.writer(rows)"),
     chunk("server/shop/coupon/service.py",
           "import csv\n\nfrom shop.coupon.repository import CouponRepository",
           kind="module_gap", start=1, name="<module>")),
    ("R2",
     chunk("server/shop/coupon/service.py",
           "def helper():\n    from shop.order.service import order as order_service\n"
           "    return order_service",
           kind="function"),
     chunk("server/shop/coupon/service.py",
           "def helper():\n    return 'import csv is not code here'",
           kind="function")),
    ("R3",
     chunk("server/shop/coupon/service.py",
           "from shop.member.service import member_service",
           kind="module_gap", start=1, name="<module>"),
     chunk("server/shop/coupon/service.py",
           "from shop.member.service import member as member_service\n"
           "from shop.authz.service import get_accessible_ids",
           kind="module_gap", start=1, name="<module>")),
    ("R3",
     chunk("server/shop/member/service.py",
           "member_service = MemberService()",
           kind="module_gap", start=90, name="<module>"),
     chunk("server/shop/member/service.py",
           "member = MemberService()",
           kind="module_gap", start=90, name="<module>")),
    ("R4",
     chunk("server/shop/coupon/service.py",
           "    async def create(self, session, customer):\n"
           "        coupon = Coupon(\n"
           "            code='X',\n"
           "            customer_id=customer.id,\n"
           "        )"),
     chunk("server/shop/coupon/service.py",
           "    async def create(self, session, customer, charge):\n"
           "        coupon = Coupon(code='X', customer=customer, processor_id=charge.id)\n"
           "        enqueue_job('coupon.created', coupon_id=coupon.id)")),
    ("R5",
     chunk("server/shop/coupon/endpoints.py",
           "async def list_coupons():\n"
           "    async with read_session_factory() as session:\n"
           "        return await coupon_service.list(session)",
           kind="function"),
     chunk("server/shop/coupon/endpoints.py",
           "async def list_coupons(session: AsyncReadSession = Depends(get_db_read_session)):\n"
           "    async with session.begin_nested():\n"
           "        return await coupon_service.list(session)",
           kind="function")),
    ("R5",
     chunk("server/shop/coupon/endpoints.py",
           "async def list_coupons():\n"
           "    engine = create_async_engine(DSN)\n"
           "    return engine",
           kind="function"),
     chunk("server/shop/coupon/tasks.py",
           "async def nightly():\n"
           "    async with AsyncSessionMaker() as session:\n"
           "        await coupon_service.expire(session)",
           kind="function")),
]


@pytest.mark.parametrize(("rule_id", "violating", "clean"), SIGNAL_CASES)
def test_signal_matches_violation_and_not_clean_code(
    rule_id: str, violating: Chunk, clean: Chunk
) -> None:
    assert rule_id in [m.rule_id for m in signal_matches(violating, POLAR_SIGNALS)]
    assert rule_id not in [m.rule_id for m in signal_matches(clean, POLAR_SIGNALS)]


def test_every_rule_with_signals_is_tested() -> None:
    assert {s.rule_id for s in POLAR_SIGNALS} == {rule_id for rule_id, _, _ in SIGNAL_CASES}


def test_match_reports_the_first_matching_line() -> None:
    c = chunk("server/shop/coupon/service.py",
              "    async def get(self, session):\n        x = 1\n        import csv", start=40)
    assert [(m.rule_id, m.line) for m in signal_matches(c, POLAR_SIGNALS)] == [("R2", 42)]


# ---- config validation of the new block ----------------------------------------


@pytest.mark.parametrize(
    ("signals", "message"),
    [
        ({"patterns": ["select("]}, "not a valid regular expression"),
        ({"patterns": [r"\s*"]}, "matches empty text"),
        ({"patterns": []}, "at least 1 item"),
        ({"patterns": ["x"], "chunk_kinds": ["file"]}, "chunk_kinds"),
        ({"patterns": ["x"], "paths": [" "]}, "a path glob is empty"),
        ({"patterns": ["x"], "regex": ["y"]}, "Extra inputs are not permitted"),
    ],
)
def test_violation_signals_are_validated(signals: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ViolationSignals.model_validate(signals)


def test_violation_signals_are_optional() -> None:
    rule = Rule.model_validate({"id": "Q1", "name": "n", "text": "t", "source": "s",
                                "examples": [{"file": "a.py", "line": 1}]})
    assert rule.violation_signals is None
    assert compile_signals([rule]) == []


# ---- filtering retrieved candidates ---------------------------------------------

Q_SIGNALS = ViolationSignals(paths=["**/service.py"], patterns=[r"\bselect\("])


def with_signals(repo: Repository, signals: ViolationSignals = Q_SIGNALS) -> Repository:  # noqa: F811
    """The test repository with violation signals on its first rule (Q1)."""
    rules = [r.model_copy(update={"violation_signals": signals}) if r.id == "Q1" else r
             for r in repo.rules.rules]
    return repo.model_copy(update={"rules": repo.rules.model_copy(update={"rules": rules})})


LEGACY = chunk("shop/legacy/service.py",
               "    async def get(self, session, id):\n"
               "        return await session.execute(select(Legacy))", start=4,
               name="LegacyService.get")


def hits(n_clean: int, legacy_at: tuple[int, ...]) -> list[Hit]:
    """Candidates: clean chunks, with legacy (violating) chunks at the given 0-based places."""
    out, clean = [], 0
    for i in range(n_clean + len(legacy_at)):
        if i in legacy_at:
            out.append(Hit(LEGACY, 0.9 - i / 100))
        else:
            out.append(Hit(chunk(f"shop/c{clean}/service.py", "    pass", start=1), 0.9 - i / 100))
            clean += 1
    return out


def test_filter_keeps_top_k_and_records_what_it_left_out() -> None:
    signals = compile_signals([Rule(id="Q1", name="n", text="t", source="s",
                                    examples=[{"file": "a.py", "line": 1}],
                                    violation_signals=Q_SIGNALS)])
    kept, left_out = filter_hits(hits(10, legacy_at=(0, 3)), signals, k=5)
    assert [h.chunk.path for h in kept] == [f"shop/c{i}/service.py" for i in range(5)]
    assert [(c.path, c.rank, c.rule_ids, c.matches[0].line) for c in left_out] == [
        ("shop/legacy/service.py", 1, ["Q1"], 5),
        ("shop/legacy/service.py", 4, ["Q1"], 5),
    ]


def test_filter_stops_at_k_and_may_return_fewer() -> None:
    signals = compile_signals([Rule(id="Q1", name="n", text="t", source="s",
                                    examples=[{"file": "a.py", "line": 1}],
                                    violation_signals=Q_SIGNALS)])
    kept, left_out = filter_hits(hits(6, legacy_at=(5,)), signals, k=5)
    assert len(kept) == 5 and left_out == []  # the late violating candidate was never needed
    kept, left_out = filter_hits(hits(2, legacy_at=(0, 1, 2)), signals, k=5)
    assert len(kept) == 2 and len(left_out) == 3


def test_quality_filter_asks_for_more_candidates() -> None:
    asked: list[int] = []

    def base(query: str, k: int) -> list[Hit]:
        asked.append(k)
        return hits(20, legacy_at=(1,))[:k]

    quality = QualityFilter(base, compile_signals([Rule(
        id="Q1", name="n", text="t", source="s", examples=[{"file": "a.py", "line": 1}],
        violation_signals=Q_SIGNALS)]))
    assert len(quality("query", 5)) == 5
    assert asked == [CANDIDATES]
    assert [c.rank for c in quality.left_out] == [2]


# ---- reference examples ---------------------------------------------------------


def test_reference_examples_pass_the_signals(repo: Repository) -> None:  # noqa: F811
    # The Q1 reference example in repository.py uses select(), but the signal
    # only covers service files.
    assert check_references(with_signals(repo)) == []


def test_too_broad_signal_is_reported_on_reference_examples(repo: Repository) -> None:  # noqa: F811
    broad = ViolationSignals(patterns=[r"\bselect\("])  # every path, repository files too
    [problem] = check_references(with_signals(repo, broad))
    assert (problem.example_rule_id, problem.file, problem.line) == (
        "Q1", "shop/coupon/repository.py", 6)
    assert problem.describe() == (
        "Q1 example shop/coupon/repository.py:6 - chunk 5-7 matches Q1 at line 6")


def test_validate_config_reports_a_too_broad_signal(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    rules_path = tmp_path / "repos" / "demo" / "rules.json"
    data = json.loads(rules_path.read_text(encoding="utf-8"))
    data["rules"][0]["violation_signals"] = {"paths": ["**/service.py"], "patterns": [r"\bselect\("]}
    rules_path.write_text(json.dumps(data), encoding="utf-8")
    report = validate_repository("demo", tmp_path / "repos", environ={}, head_reader=lambda _: "c" * 40)
    assert report.ok, [c.message for c in report.repo_checks if not c.ok]
    assert "every reference example passes all violation signals" in [
        c.message for c in report.repo_checks]

    data["rules"][0]["violation_signals"] = {"patterns": [r"\bselect\("]}
    rules_path.write_text(json.dumps(data), encoding="utf-8")
    report = validate_repository("demo", tmp_path / "repos", environ={}, head_reader=lambda _: "c" * 40)
    assert not report.ok
    assert any("too broad" in c.message and "repository.py:6" in c.message
               for c in report.repo_checks)


def test_index_report_counts_per_rule_without_code() -> None:
    rules = load_rules("polar").rules
    chunks = [v for _, v, _ in SIGNAL_CASES] + [c for _, _, c in SIGNAL_CASES]
    text = "\n".join(index_report(chunks, rules))
    assert "R5  Sessions come from dependency injection in endpoints:     2 of 20 chunks" in text
    assert "server/shop/coupon/endpoints.py:10-12  function f  first match at line 11" in text
    assert "read_session_factory" not in text  # locations only, never code


# ---- in the check pipeline and the API ---------------------------------------------


def legacy_first(query: str, k: int) -> list[Hit]:
    return [Hit(LEGACY, 0.95), Hit(RETRIEVED, 0.93)][:k]


def test_check_never_shows_a_violating_chunk_and_records_it(
    repo: Repository, tmp_path: Path  # noqa: F811
) -> None:
    client = FakeClient(response([good_finding()]))
    result = run(with_signals(repo), client, tmp_path, retriever=legacy_first)

    assert "shop/legacy/service.py" not in client.user
    assert "select(Legacy)" not in client.user
    assert [(b.evidence_id, b.path) for b in result.retrieved] == [("E3", "shop/order/service.py")]
    [left_out] = result.evidence_filtered
    assert (left_out.path, left_out.rank, left_out.rule_ids) == ("shop/legacy/service.py", 1, ["Q1"])
    assert len(result.findings) == 1  # validation is unchanged

    log = json.loads((tmp_path / "logs" / "checks.jsonl").read_text(encoding="utf-8"))
    assert log["evidence_filtered"] == [
        {"path": "shop/legacy/service.py", "lines": "4-5", "rule_ids": ["Q1"]}]
    assert "select(Legacy)" not in json.dumps(log)
    assert "Left out of the evidence (they break a rule themselves): 1 chunks" in format_text(result)
    assert json.loads(format_json(result))["evidence_filtered"][0]["path"] == "shop/legacy/service.py"


def test_without_signals_or_retrieval_nothing_is_filtered(
    repo: Repository, tmp_path: Path  # noqa: F811
) -> None:
    client = FakeClient()
    assert run(repo, client, tmp_path, retriever=legacy_first).evidence_filtered == []
    assert "shop/legacy/service.py" in client.user  # no signals: shown as before
    assert run(with_signals(repo), client, tmp_path, retriever=None).evidence_filtered == []


class LegacySearcher:
    chunk_count = 2

    def search(self, query: str, k: int = 5) -> list[Hit]:
        return legacy_first(query, k)


def test_api_response_lists_filtered_chunks_without_their_code(
    repo: Repository, tmp_path: Path  # noqa: F811
) -> None:
    env = Env(with_signals(repo), tmp_path, searcher=LegacySearcher())
    plain = Env(repo, tmp_path / "plain", searcher=LegacySearcher())
    data, before = env.check().json(), plain.check().json()
    assert set(data) == set(before)  # the same fields with or without a filtered chunk
    assert before["evidence_filtered"] == []
    [left_out] = data["evidence_filtered"]
    assert (left_out["path"], left_out["start_line"], left_out["end_line"], left_out["rank"]) == (
        "shop/legacy/service.py", 4, 5, 1)
    assert [m["rule_id"] for m in left_out["matches"]] == ["Q1"]
    assert "select(Legacy)" not in json.dumps(data["evidence_filtered"])  # never its code
    assert data["retrieval_candidates"] == 2
    assert [b["path"] for b in data["evidence"] if b["source"] == "retrieved"] == [
        "shop/order/service.py"]
    log = json.loads(env.check_log.read_text(encoding="utf-8"))
    assert log["evidence_filtered"][0]["rule_ids"] == ["Q1"]
    assert (log["retrieval_candidates"], log["filtered_count"]) == (2, 1)
