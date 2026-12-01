"""Tests for diff checks: the parser, the check pipeline and POST /api/check.

No test calls the real API or reads the real target clone: the tiny
fictional repository, the fake model client and the fake searcher come from
test_checking.py and test_api.py. All diffs are fictional.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import backend.checking.diff_check as diff_check
from backend.checking.diff_check import run_diff_check
from backend.checking.diff_parser import parse_diff
from backend.checking.model import output_schema
from backend.checking.pipeline import MAX_SNIPPET_BYTES, MAX_SNIPPET_LINES, CheckError
from backend.checking.prompt import DIFF_NOTES
from backend.checking.schemas import ModelDiffOutput
from backend.checking.validation import NOT_ADDED
from backend.config import Repository
from backend.tests.test_api import MARKER, Env, assert_safe
from backend.tests.test_checking import (  # noqa: F401  (repo is a fixture)
    SETTINGS,
    FakeClient,
    at_pinned,
    fake_retriever,
    good_finding,
    repo,
    response,
)

# New-file lines: 10-12 context, 13-15 added, 16-18 context.
SERVICE_DIFF = """\
diff --git a/shop/gift/service.py b/shop/gift/service.py
index 1a2b3c4..5d6e7f8 100644
--- a/shop/gift/service.py
+++ b/shop/gift/service.py
@@ -10,6 +10,9 @@ class GiftService:
     async def get(self, session, id):
         repository = GiftRepository.from_session(session)
         return await repository.get_by_id(id)
+
+    async def by_code(self, session, code):
+        return await session.execute(select(Gift).where(Gift.code == code))


 gift = GiftService()
"""

# Two hunks: new-file lines 1-4 (1-3 added) and 20-24 (22 added, one line deleted).
UTILS_DIFF = """\
diff --git a/shop/gift/utils.py b/shop/gift/utils.py
index 0a0a0a0..1b1b1b1 100644
--- a/shop/gift/utils.py
+++ b/shop/gift/utils.py
@@ -1 +1,4 @@
+import uuid
+from sqlalchemy import select
+
 from shop.gift.models import Gift
@@ -17,5 +20,5 @@ def code_of(gift):
     value = gift.code

-    return value.lower()
+    return value.upper()


"""

README_DIFF = """\
diff --git a/README.md b/README.md
index 2c2c2c2..3d3d3d3 100644
--- a/README.md
+++ b/README.md
@@ -1 +1 @@
-# Shop
+# Shop service
"""

QUERY_LINE = "        return await session.execute(select(Gift).where(Gift.code == code))"


def numbers(file: Any, added: bool) -> list[int]:
    return [line.number for line in file.lines if line.added is added]


def diff_finding(**changes: Any) -> dict[str, Any]:
    """A finding on SERVICE_DIFF that passes every check."""
    finding = good_finding(
        path="shop/gift/service.py",
        snippet_start_line=15,
        snippet_end_line=15,
        snippet_quote="return await session.execute(select(Gift).where(Gift.code == code))",
    )
    finding.update(changes)
    return finding


def run(repo: Repository, client: FakeClient, tmp_path: Path, diff: str = SERVICE_DIFF, **kw: Any):
    kw.setdefault("retriever", fake_retriever())
    return run_diff_check(
        repo,
        diff,
        settings=SETTINGS,
        client=client,
        head_reader=at_pinned,
        log_path=tmp_path / "logs" / "checks.jsonl",
        **kw,
    )


# ---- parser -----------------------------------------------------------------


def test_parser_reads_a_single_file_with_new_file_line_numbers() -> None:
    parsed = parse_diff(SERVICE_DIFF)
    assert parsed.skipped == []
    [file] = parsed.files
    assert (file.path, file.old_path, file.status) == ("shop/gift/service.py", None, "modified")
    assert numbers(file, added=True) == [13, 14, 15]
    assert numbers(file, added=False) == [10, 11, 12, 16, 17, 18]
    assert file.lines[5].text == QUERY_LINE
    assert file.lines[6].text == ""  # a context line that is empty


def test_parser_reads_several_files_and_hunks_and_drops_deleted_lines() -> None:
    parsed = parse_diff(SERVICE_DIFF + UTILS_DIFF)
    assert [f.path for f in parsed.files] == ["shop/gift/service.py", "shop/gift/utils.py"]
    utils = parsed.files[1]
    assert [(h.start_line, h.end_line) for h in utils.hunks] == [(1, 4), (20, 24)]
    assert numbers(utils, added=True) == [1, 2, 3, 22]
    texts = [line.text for line in utils.lines]
    assert "    return value.upper()" in texts
    assert "    return value.lower()" not in texts  # deleted lines are not kept


def test_parser_reads_a_renamed_file_under_its_new_path() -> None:
    diff = """\
diff --git a/shop/gift/old_service.py b/shop/gift/service.py
similarity index 91%
rename from shop/gift/old_service.py
rename to shop/gift/service.py
index 1a2b3c4..5d6e7f8 100644
--- a/shop/gift/old_service.py
+++ b/shop/gift/service.py
@@ -3,2 +3,3 @@
 class GiftService:
+    pass
     name = "gift"
"""
    [file] = parse_diff(diff).files
    assert (file.path, file.old_path, file.status) == (
        "shop/gift/service.py",
        "shop/gift/old_service.py",
        "renamed",
    )
    assert numbers(file, added=True) == [4]


def test_parser_skips_a_rename_without_changes_and_a_deleted_file() -> None:
    diff = """\
diff --git a/shop/a.py b/shop/b.py
similarity index 100%
rename from shop/a.py
rename to shop/b.py
diff --git a/shop/gone.py b/shop/gone.py
deleted file mode 100644
index 1a2b3c4..0000000
--- a/shop/gone.py
+++ /dev/null
@@ -1,2 +0,0 @@
-import uuid
-x = 1
""" + SERVICE_DIFF
    parsed = parse_diff(diff)
    assert [f.path for f in parsed.files] == ["shop/gift/service.py"]
    assert [(s.path, s.reason) for s in parsed.skipped] == [
        ("shop/b.py", "no added lines"),
        ("shop/gone.py", "deleted file"),
    ]


def test_parser_reads_a_new_file_from_line_1() -> None:
    diff = """\
diff --git a/shop/gift/new.py b/shop/gift/new.py
new file mode 100644
index 0000000..1a2b3c4
--- /dev/null
+++ b/shop/gift/new.py
@@ -0,0 +1,2 @@
+import uuid
+x = uuid.uuid4()
"""
    [file] = parse_diff(diff).files
    assert file.status == "added" and numbers(file, added=True) == [1, 2]


def test_parser_skips_non_python_files() -> None:
    parsed = parse_diff(README_DIFF + SERVICE_DIFF)
    assert [f.path for f in parsed.files] == ["shop/gift/service.py"]
    assert [(s.path, s.reason) for s in parsed.skipped] == [("README.md", "not a Python file")]


def test_parser_reads_plain_diff_u_and_no_newline_markers() -> None:
    diff = """\
--- shop/gift/models.py\t2026-11-01 10:00:00
+++ shop/gift/models.py\t2026-11-02 10:00:00
@@ -1,2 +1,2 @@
 class Gift:
-    code = None
\\ No newline at end of file
+    code: str
\\ No newline at end of file
"""
    [file] = parse_diff(diff).files
    assert file.path == "shop/gift/models.py"
    assert [(line.number, line.added) for line in file.lines] == [(1, False), (2, True)]


def test_parser_tolerates_trailing_context_cut_by_an_editor() -> None:
    # The last three context lines (16-18) are gone.
    cut = SERVICE_DIFF.rsplit(" gift = GiftService()", 1)[0].rstrip()
    [file] = parse_diff(cut).files
    assert numbers(file, added=True) == [13, 14, 15]


@pytest.mark.parametrize(
    "diff",
    [
        "diff --git a/logo.png b/logo.png\nindex 1..2 100644\n"
        "Binary files a/logo.png and b/logo.png differ\n",
        "diff --git a/logo.png b/logo.png\nnew file mode 100644\nGIT binary patch\nliteral 12\nabc\n",
    ],
)
def test_parser_rejects_binary_diffs(diff: str) -> None:
    with pytest.raises(CheckError, match="binary file") as info:
        parse_diff(SERVICE_DIFF + diff)
    assert info.value.reason == "input"


@pytest.mark.parametrize(
    ("diff", "message"),
    [
        ("", "The diff is empty."),
        ("   \n\n  ", "The diff is empty."),
        ("def f():\n    return 1\n", "not a unified diff"),
        ("@@ -1 +1 @@\n-a\n+b\n", "comes before its file header"),
        (SERVICE_DIFF.replace("@@ -10,6 +10,9 @@", "@@ -10,6 +10,5 @@"), "does not match"),
        (SERVICE_DIFF.replace("@@ -10,6 +10,9 @@", "@@ -10,6 +10,8 @@"), "does not match"),
        (SERVICE_DIFF.replace("@@ -10,6 +10,9 @@", "@@ -10,3 +10,3 @@"), "more lines than"),
        (SERVICE_DIFF.split("+\n")[0], "ends in the middle"),
        (SERVICE_DIFF + SERVICE_DIFF, "more than once"),
        ("diff --cc a.py\n--- a/a.py\n+++ b/a.py\n@@@ -1,1 -1,1 +1,1 @@@\n", "combined"),
    ],
)
def test_parser_rejects_empty_and_malformed_diffs(diff: str, message: str) -> None:
    with pytest.raises(CheckError, match=message) as info:
        parse_diff(diff)
    assert info.value.reason == "input"


def test_parser_uses_the_snippet_size_limits() -> None:
    with pytest.raises(CheckError, match="bytes") as info:
        parse_diff(SERVICE_DIFF + "+" + "x" * MAX_SNIPPET_BYTES)
    assert info.value.reason == "too_large"
    with pytest.raises(CheckError, match="lines") as info:
        parse_diff(SERVICE_DIFF + "\n" * (MAX_SNIPPET_LINES + 5) + "x")
    assert info.value.reason == "too_large"
    with pytest.raises(CheckError, match="NUL"):
        parse_diff(SERVICE_DIFF + "+a\x00b\n")


def test_parser_skips_unusual_paths() -> None:
    diff = SERVICE_DIFF.replace("shop/gift/service.py", 'shop/gift/se"rvice.py')
    parsed = parse_diff(diff)
    assert parsed.files == []
    assert parsed.skipped[0].reason == "unsupported characters in the file path"


# ---- check ------------------------------------------------------------------


def test_one_prompt_holds_every_file_with_new_file_numbers(repo: Repository, tmp_path: Path) -> None:
    client = FakeClient()
    queries: list[str] = []
    run(repo, client, tmp_path, SERVICE_DIFF + README_DIFF + UTILS_DIFF,
        retriever=fake_retriever(queries))
    assert len(client.calls) == 1  # one model call for the whole diff
    assert DIFF_NOTES in client.system
    user = client.user
    assert '<file path="shop/gift/service.py" status="modified">' in user
    assert '<file path="shop/gift/utils.py" status="modified">' in user
    assert "README.md" not in user  # skipped files are not sent
    assert f"15 + | {QUERY_LINE}" in user
    assert "12   |         return await repository.get_by_id(id)" in user
    assert "value.lower()" not in user  # deleted lines are not sent
    assert user.index("shop/gift/service.py") < user.index("<reference_examples>")
    # The output schema asks for the file path; the snippet schema does not.
    schema = client.calls[0]["output_config"]["format"]["schema"]
    assert schema == output_schema(ModelDiffOutput)
    assert "path" in json.dumps(schema) and "path" not in json.dumps(output_schema())
    # One retrieval for the whole diff, each file headed by its path.
    assert len(queries) == 1
    assert queries[0].startswith("# shop/gift/service.py\n")
    assert "\n\n# shop/gift/utils.py\n" in queries[0]


def test_finding_on_added_lines_is_kept_with_its_path(repo: Repository, tmp_path: Path) -> None:
    result = run(repo, FakeClient(response([diff_finding()])), tmp_path)
    [finding] = result.findings
    assert finding.path == "shop/gift/service.py"
    assert (finding.snippet_start_line, finding.snippet_end_line) == (15, 15)
    assert result.dropped == [] and result.rules_checked == 2
    data = result.model_dump(mode="json")
    assert data["input"] == "diff" and data["skipped"] == []
    hunk = data["files"][0]["hunks"][0]
    assert (hunk["start_line"], hunk["end_line"]) == (10, 18)
    assert hunk["lines"][5] == {"number": 15, "text": QUERY_LINE, "added": True}
    assert data["files"][0]["added_lines"] == 3


def test_findings_on_context_lines_are_dropped(repo: Repository, tmp_path: Path) -> None:
    context_only = diff_finding(
        snippet_start_line=11,
        snippet_end_line=12,
        snippet_quote="repository = GiftRepository.from_session(session)",
    )
    # The range touches an added line, but the quote is from a context line.
    quote_on_context = diff_finding(
        snippet_start_line=12,
        snippet_end_line=13,
        snippet_quote="return await repository.get_by_id(id)",
    )
    result = run(repo, FakeClient(response([context_only, quote_on_context])), tmp_path)
    assert result.findings == []
    assert [(d.path, d.snippet_start_line, d.reason) for d in result.dropped] == [
        ("shop/gift/service.py", 11, NOT_ADDED),
        ("shop/gift/service.py", 12, NOT_ADDED),
    ]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"path": "shop/gift/other.py"}, "is not a checked file of the diff"),
        ({"path": "README.md"}, "is not a checked file of the diff"),
        ({"snippet_start_line": 3, "snippet_end_line": 3}, "not shown lines"),
        ({"snippet_start_line": 15, "snippet_end_line": 25}, "not shown lines"),
        ({"snippet_quote": "select(Coupon)"}, "snippet quote not found"),
        ({"rule_id": "Q9"}, "not in rules.json"),
        ({"evidence": []}, "no evidence cited"),
    ],
)
def test_diff_findings_without_real_evidence_are_dropped(
    repo: Repository, tmp_path: Path, changes: dict[str, Any], reason: str
) -> None:
    result = run(repo, FakeClient(response([diff_finding(**changes)])), tmp_path, SERVICE_DIFF + README_DIFF)
    assert result.findings == []
    assert reason in result.dropped[0].reason


def test_a_finding_without_a_path_does_not_match_the_schema(repo: Repository, tmp_path: Path) -> None:
    finding = diff_finding()
    del finding["path"]
    result = run(repo, FakeClient(response([finding, diff_finding()])), tmp_path)
    assert len(result.findings) == 1
    assert result.dropped[0].path is None
    assert "does not match the output schema" in result.dropped[0].reason


def test_line_numbers_map_to_the_new_file_in_a_second_hunk(repo: Repository, tmp_path: Path) -> None:
    finding = diff_finding(
        path="shop/gift/utils.py",
        snippet_start_line=22,
        snippet_end_line=22,
        snippet_quote="return value.upper()",
    )
    result = run(repo, FakeClient(response([finding])), tmp_path, SERVICE_DIFF + UTILS_DIFF)
    [kept] = result.findings
    assert (kept.path, kept.snippet_start_line) == ("shop/gift/utils.py", 22)


def test_nothing_to_check_makes_no_model_call(repo: Repository, tmp_path: Path) -> None:
    client = FakeClient()
    with pytest.raises(CheckError, match="no added lines in Python files") as info:
        run(repo, client, tmp_path, README_DIFF)
    assert info.value.reason == "input" and client.calls == []


def test_a_diff_over_the_prompt_limit_asks_for_fewer_files(
    repo: Repository, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(diff_check, "MAX_PROMPT_CHARS", 1000)
    client = FakeClient()
    with pytest.raises(CheckError, match="Check fewer files") as info:
        run(repo, client, tmp_path)
    assert info.value.reason == "too_large" and client.calls == []


def test_the_log_line_holds_metadata_only(repo: Repository, tmp_path: Path) -> None:
    diff = SERVICE_DIFF.replace("gift = GiftService()", f"gift = GiftService()  # {MARKER}")
    run(repo, FakeClient(response([diff_finding()])), tmp_path, diff + README_DIFF)
    text = (tmp_path / "logs" / "checks.jsonl").read_text(encoding="utf-8")
    assert MARKER not in text and "select(Gift)" not in text
    entry = json.loads(text)
    assert entry["input"] == "diff"
    assert entry["files"] == [
        {"path": "shop/gift/service.py", "status": "modified", "added_lines": 3, "shown_lines": 9}
    ]
    assert entry["skipped"] == [{"path": "README.md", "reason": "not a Python file"}]
    assert entry["findings"][0]["path"] == "shop/gift/service.py"
    assert entry["findings"][0]["lines"] == "15-15"


# ---- API --------------------------------------------------------------------


def post(env: Env, body: dict[str, Any]) -> Any:
    return env.http.post(
        "/api/check", content=json.dumps(body), headers={"content-type": "application/json"}
    )


@pytest.fixture()
def diff_env(repo: Repository, tmp_path: Path) -> Env:  # noqa: F811
    return Env(repo, tmp_path, client=FakeClient(response([diff_finding()])))


def test_api_checks_a_diff(diff_env: Env) -> None:
    res = post(diff_env, {"repo": "demo", "diff": SERVICE_DIFF + README_DIFF})
    assert res.status_code == 200
    data = res.json()
    assert data["input"] == "diff" and len(data["check_id"]) == 32
    assert data["header"].startswith("Checked against 2 project rules")
    [finding] = data["findings"]
    assert finding["path"] == "shop/gift/service.py" and finding["snippet_start_line"] == 15
    assert finding["evidence"][0]["block"]["path"] == "shop/coupon/service.py"
    assert data["files"][0]["path"] == "shop/gift/service.py"
    assert data["skipped"] == [{"path": "README.md", "reason": "not a Python file"}]
    assert diff_env.searcher.queries[0].startswith("# shop/gift/service.py")
    timings = data["timings_ms"]
    assert set(timings) == {
        "input", "retrieval", "filter", "references", "prompt", "model", "validation", "total"}
    assert timings["total"] >= timings["model"] >= 0
    assert data["retrieval_candidates"] == 1 and data["evidence_filtered"] == []
    assert json.loads(diff_env.check_log.read_text(encoding="utf-8"))["timings_ms"] == timings

    # A decision can be saved on a diff finding, as on a snippet finding.
    saved = diff_env.http.post(
        "/api/decisions",
        json={"check_id": data["check_id"], "finding_index": 0, "decision": "accept"},
    )
    assert saved.status_code == 200


def test_api_checks_a_diff_without_retrieval(diff_env: Env) -> None:
    res = post(diff_env, {"repo": "demo", "diff": SERVICE_DIFF, "retrieval": False})
    assert res.status_code == 200 and res.json()["retrieval"] is False
    assert diff_env.searcher.queries == []


@pytest.mark.parametrize(
    "body",
    [
        {"repo": "demo", "snippet": "x = 1", "diff": SERVICE_DIFF},
        {"repo": "demo"},
        {"repo": "demo", "snippet": None, "diff": None},
    ],
)
def test_api_wants_exactly_one_of_snippet_or_diff(diff_env: Env, body: dict[str, Any]) -> None:
    res = post(diff_env, body)
    assert res.status_code == 422
    assert res.json() == {
        "detail": "The request is not valid: Send exactly one of snippet, diff or pr_number.",
        "code": "invalid_request",
    }
    assert diff_env.client.calls == []


@pytest.mark.parametrize(
    ("diff", "status", "code"),
    [
        (f"def f():\n    return '{MARKER}'\n", 422, "input"),
        (SERVICE_DIFF + f"+{MARKER}\n", 422, "input"),  # more lines than the header says
        (README_DIFF.replace("Shop service", MARKER), 422, "input"),  # nothing to check
        (
            SERVICE_DIFF.replace("@@ -10,6 +10,9 @@ class GiftService:", f"@@ -10,6 +10,9 {MARKER}"),
            422,
            "input",
        ),
        (SERVICE_DIFF + f"# {MARKER}\n" * (MAX_SNIPPET_LINES + 1), 413, "too_large"),
    ],
)
def test_api_diff_errors_are_safe_and_spend_nothing(
    diff_env: Env, diff: str, status: int, code: str
) -> None:
    res = post(diff_env, {"repo": "demo", "diff": diff})
    assert (res.status_code, res.json()["code"]) == (status, code)
    assert_safe(res)
    assert diff_env.client.calls == [] and diff_env.searcher.queries == []
    assert MARKER not in diff_env.logs()


def test_api_diff_log_holds_no_code(diff_env: Env) -> None:
    diff = SERVICE_DIFF.replace("gift = GiftService()", f"gift = GiftService()  # {MARKER}")
    assert post(diff_env, {"repo": "demo", "diff": diff}).status_code == 200
    assert MARKER not in diff_env.logs()
