"""Tests for the HTTP API (backend.api).

No test calls the real Anthropic API, loads the embedding model, or reads
the real target clone: the app is built from a tiny fictional repository, a
fake model client and a fake searcher. MARKER is put into submitted code so
the tests can prove that no response or log line ever repeats it.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import anthropic
import pytest
from fastapi.testclient import TestClient

import backend.api.__main__ as api_main
from backend.api.app import MAX_BODY_BYTES, create_app
from backend.api.services import RepoService, Services, load_services
from backend.checking.pipeline import MAX_SNIPPET_BYTES, MAX_SNIPPET_LINES
from backend.config import Repository
from backend.indexing.store import Hit
from backend.tests.test_checking import (  # noqa: F401  (repo is a fixture)
    COMMIT,
    FAKE_KEY,
    RETRIEVED,
    SETTINGS,
    SNIPPET,
    FakeClient,
    _status_error,
    at_pinned,
    good_finding,
    repo,
    response,
)

MARKER = "MARKER-3f9c1e-never-echoed"


class FakeSearcher:
    chunk_count = 1

    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, k: int = 5) -> list[Hit]:
        self.queries.append(query)
        return [Hit(RETRIEVED, 0.93)]


class Env:
    """One test app with its fakes and log files."""

    def __init__(self, repo: Repository, tmp_path: Path, **changes: Any) -> None:
        self.client = changes.pop("client", FakeClient(response([good_finding()])))
        self.searcher = changes.pop("searcher", FakeSearcher())
        self.check_log = tmp_path / "logs" / "checks.jsonl"
        self.decisions_log = tmp_path / "logs" / "decisions.jsonl"
        fields: dict[str, Any] = {
            "repos": {"demo": RepoService(repo, self.searcher)},
            "settings": SETTINGS,
            "client": self.client,
            "model_name": SETTINGS.model,
            "head_reader": at_pinned,
            "check_log": self.check_log,
            "decisions_log": self.decisions_log,
        }
        fields.update(changes)
        self.http = TestClient(create_app(Services(**fields)), raise_server_exceptions=False)

    def check(self, snippet: str = SNIPPET, **body: Any) -> Any:
        # json.dumps escapes non-ASCII, so even a lone surrogate ("\ud800") can be sent.
        payload = json.dumps({"repo": "demo", "snippet": snippet, **body})
        return self.http.post(
            "/api/check", content=payload, headers={"content-type": "application/json"}
        )

    def logs(self) -> str:
        return "".join(
            p.read_text(encoding="utf-8") for p in (self.check_log, self.decisions_log) if p.exists()
        )


@pytest.fixture()
def env(repo: Repository, tmp_path: Path) -> Env:  # noqa: F811
    return Env(repo, tmp_path)


def with_marker(snippet: str = SNIPPET) -> str:
    return snippet + f"\n# {MARKER}"


def assert_safe(res: Any) -> None:
    """An error response: one safe line, no submitted code, no trace, no key."""
    text = res.text
    assert MARKER not in text and "select(Coupon)" not in text
    assert "Traceback" not in text and 'File "' not in text
    assert FAKE_KEY not in text
    data = res.json()
    assert set(data) == {"detail", "code"} and "\n" not in data["detail"]


# ---- read-only endpoints ----------------------------------------------------


def test_health_reports_status_without_any_secret(env: Env) -> None:
    res = env.http.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    session = data.pop("session")
    assert len(session) == 32 and session == env.http.get("/api/health").json()["session"]
    assert data == {
        "status": "ok",
        "repo": "demo",
        "repo_label": "example/shop",
        "repo_url": None,
        "rules_checked": 2,
        "index_ready": True,
        "index_chunks": 1,
        "pinned_commit": COMMIT,
        "model": "claude-test-model",
        "limits": {"snippet_bytes": MAX_SNIPPET_BYTES, "snippet_lines": MAX_SNIPPET_LINES},
    }
    assert FAKE_KEY not in res.text and "key" not in res.text.lower()
    assert res.headers["x-request-id"]


def test_every_backend_start_has_its_own_session(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    first = Env(repo, tmp_path / "a").http.get("/api/health").json()["session"]
    second = Env(repo, tmp_path / "b").http.get("/api/health").json()["session"]
    assert first != second


def test_health_when_index_and_key_are_missing(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    env = Env(
        repo, tmp_path, searcher=None, settings=None, client=None,
        settings_error="ANTHROPIC_API_KEY is not set.",
    )
    data = env.http.get("/api/health").json()
    assert data["index_ready"] is False and data["index_chunks"] is None
    assert "ANTHROPIC_API_KEY" not in json.dumps(data)


def test_repos_and_rules(env: Env) -> None:
    assert env.http.get("/api/repos").json() == {
        "repos": [{"name": "demo", "label": "example/shop"}]
    }
    data = env.http.get("/api/rules", params={"repo": "demo"}).json()
    assert data["repo"] == "demo" and data["pinned_commit"] == COMMIT
    first = data["rules"][0]
    assert first["id"] == "Q1" and first["title"] == "Queries only in repository files"
    assert first["description"].startswith("Services must not build")
    assert first["source"] == "fictional"
    assert first["examples"][0] == {"file": "shop/coupon/service.py", "line": 9, "note": None}
    assert [r["id"] for r in data["rules"]] == ["Q1", "Q2"]


def test_unknown_repository_is_404(env: Env) -> None:
    for res in (env.http.get("/api/rules", params={"repo": "other"}), env.check(repo="other")):
        assert res.status_code == 404 and res.json()["code"] == "unknown_repo"


def test_no_cors_headers_for_other_sites(env: Env) -> None:
    res = env.http.get("/api/health", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in res.headers


# ---- POST /api/check --------------------------------------------------------


def test_check_returns_the_json_result_with_evidence_lines(env: Env) -> None:
    res = env.check()
    assert res.status_code == 200
    data = res.json()
    assert len(data["check_id"]) == 32
    assert data["header"].startswith("Checked against 2 project rules")
    assert data["message"] == "1 finding."
    assert data["rules_checked"] == 2 and data["retrieval"] is True
    assert data["model"] == "claude-test-model" and data["pinned_commit"] == COMMIT
    [finding] = data["findings"]
    assert (finding["rule_id"], finding["snippet_start_line"], finding["snippet_end_line"]) == (
        "Q1", 6, 7,
    )
    [item] = finding["evidence"]
    assert (item["evidence_id"], item["start_line"], item["end_line"]) == ("E1", 9, 9)
    block = item["block"]
    assert (block["path"], block["start_line"], block["end_line"]) == (
        "shop/coupon/service.py", 1, 13,
    )
    assert block["lines"][8] == "        repository = CouponRepository.from_session(session)"
    assert env.searcher.queries == [SNIPPET]
    assert len(env.client.calls) == 1  # one model call per check
    assert json.loads(env.check_log.read_text(encoding="utf-8"))["check_id"] == data["check_id"]


STEP_NAMES = {"input", "retrieval", "filter", "references", "prompt", "model", "validation", "total"}


def test_check_reports_step_times_and_counts_in_response_and_log(env: Env) -> None:
    data = env.check().json()
    timings = data["timings_ms"]
    assert set(timings) == STEP_NAMES
    assert all(isinstance(ms, int) and ms >= 0 for ms in timings.values())
    assert timings["total"] >= max(ms for name, ms in timings.items() if name != "total")
    assert data["retrieval_candidates"] == 1 and data["evidence_filtered"] == []
    assert data["backend_session"] == env.http.get("/api/health").json()["session"]
    log = json.loads(env.check_log.read_text(encoding="utf-8"))
    assert log["timings_ms"] == timings
    assert (log["retrieval_candidates"], log["filtered_count"]) == (1, 0)


def test_check_without_retrieval_spends_no_time_searching(env: Env) -> None:
    data = env.check(retrieval=False).json()
    assert (data["timings_ms"]["retrieval"], data["timings_ms"]["filter"]) == (0, 0)
    assert data["retrieval_candidates"] == 0


def test_check_with_no_finding_says_no_confident_finding(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    env = Env(repo, tmp_path, client=FakeClient(response([good_finding(rule_id="Q9")])))
    data = env.check().json()
    assert data["findings"] == [] and data["message"] == "No confident finding."
    assert data["header"].startswith("Checked against 2 project rules")
    assert "not in rules.json" in data["dropped"][0]["reason"]


def test_check_without_retrieval_skips_the_index(env: Env) -> None:
    data = env.check(retrieval=False).json()
    assert data["retrieval"] is False and env.searcher.queries == []
    assert "<retrieved_code>\n(none)\n</retrieved_code>" in env.client.user


def test_index_not_ready_is_503_unless_retrieval_is_off(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    env = Env(repo, tmp_path, searcher=None)
    res = env.check(with_marker())
    assert res.status_code == 503 and res.json()["code"] == "index_not_ready"
    assert_safe(res)
    assert env.check(retrieval=False).status_code == 200


def test_missing_key_is_503_with_one_clear_line(repo: Repository, tmp_path: Path) -> None:  # noqa: F811
    message = "ANTHROPIC_API_KEY is not set. Add it to .env (see .env.example)."
    env = Env(repo, tmp_path, settings=None, client=None, settings_error=message)
    res = env.check(with_marker())
    assert res.status_code == 503 and res.json() == {"detail": message, "code": "not_configured"}


# ---- input limits and errors ------------------------------------------------


def test_oversized_body_is_413_before_parsing(env: Env) -> None:
    big = json.dumps({"repo": "demo", "snippet": MARKER * (MAX_BODY_BYTES // len(MARKER) + 1)})
    res = env.http.post("/api/check", content=big, headers={"content-type": "application/json"})
    assert res.status_code == 413 and res.json()["code"] == "too_large"
    assert_safe(res)
    assert env.client.calls == [] and not env.check_log.exists()


def test_oversized_streamed_body_is_413(env: Env) -> None:
    chunk = (MARKER * 1000).encode("utf-8")

    def stream():  # no Content-Length header: the size is counted while reading
        for _ in range(MAX_BODY_BYTES // len(chunk) + 2):
            yield chunk

    res = env.http.post("/api/check", content=stream(), headers={"content-type": "application/json"})
    assert res.status_code == 413
    assert_safe(res)
    assert env.client.calls == []


@pytest.mark.parametrize(
    "snippet",
    [
        "x" * (MAX_SNIPPET_BYTES + 1) + MARKER,
        "\n".join(["x = 1"] * (MAX_SNIPPET_LINES + 1)) + MARKER,
    ],
)
def test_snippet_over_the_limit_is_413(env: Env, snippet: str) -> None:
    res = env.check(snippet)
    assert res.status_code == 413
    assert_safe(res)
    assert env.client.calls == []


@pytest.mark.parametrize(
    ("snippet", "detail"),
    [
        ("   \n\n  ", "The snippet is empty."),
        (f"{MARKER}\x00\x01binary", "NUL bytes"),
        (f"{MARKER}\x07\x1b[0m", "control characters"),
        (f"{MARKER}\ud800", "not valid UTF-8"),
    ],
)
def test_empty_or_binary_snippet_is_422(env: Env, snippet: str, detail: str) -> None:
    res = env.check(snippet)
    assert res.status_code == 422 and detail in res.json()["detail"]
    assert_safe(res)
    assert env.client.calls == []


@pytest.mark.parametrize(
    "body",
    [
        b'{"repo": "demo", "snippet": "\xff\xfe ' + MARKER.encode() + b'"}',  # not UTF-8
        b'{"repo": "demo", "snippet": "' + MARKER.encode() + b'"',  # not JSON
        json.dumps({"repo": "demo"}).encode(),  # snippet missing
        json.dumps({"repo": "demo", "snippet": 42, "note": MARKER}).encode(),  # wrong type
        json.dumps({"repo": "demo", "snippet": "x", "retrieval": MARKER}).encode(),
        json.dumps({"repo": f"../{MARKER}", "snippet": "x"}).encode(),
    ],
)
def test_malformed_body_is_422_without_echo(env: Env, body: bytes) -> None:
    res = env.http.post("/api/check", content=body, headers={"content-type": "application/json"})
    assert res.status_code == 422 and res.json()["code"] == "invalid_request"
    assert_safe(res)
    assert env.client.calls == []


def test_submitted_code_is_never_executed(
    repo: Repository, tmp_path: Path, capfd: pytest.CaptureFixture[str]  # noqa: F811
) -> None:
    marker_file = tmp_path / "executed.txt"
    snippet = "\n".join(
        [
            "import os, sys",
            f"open({str(marker_file)!r}, 'w').write('ran')",
            f"print({MARKER!r})",
            f"os.system('echo {MARKER}')",
            f"sys.stderr.write({MARKER!r})",
            f"exec(\"open({str(marker_file)!r}, 'w').write('ran')\")",
        ]
    )
    env = Env(repo, tmp_path, client=FakeClient(response([])))
    assert env.check(snippet).status_code == 200
    assert not marker_file.exists()
    captured = capfd.readouterr()
    assert MARKER not in captured.out and MARKER not in captured.err
    assert MARKER in env.client.user  # it was only sent as text


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (_status_error(anthropic.AuthenticationError, 401), 502, "auth"),
        (_status_error(anthropic.NotFoundError, 404), 502, "model_not_found"),
        (_status_error(anthropic.RateLimitError, 429), 429, "rate_limit"),
        (_status_error(anthropic.InternalServerError, 500), 502, "upstream"),
        (_status_error(anthropic.BadRequestError, 400), 502, "rejected"),
        (anthropic.APITimeoutError(request=None), 504, "timeout"),  # type: ignore[arg-type]
        (RuntimeError(f"boom {FAKE_KEY} {MARKER}"), 502, "failed"),
    ],
)
def test_model_errors_become_one_clear_message(
    repo: Repository, tmp_path: Path, error: Exception, status: int, code: str  # noqa: F811
) -> None:
    env = Env(repo, tmp_path, client=FakeClient(error=error))
    res = env.check(with_marker())
    assert res.status_code == status and res.json()["code"] == code
    assert_safe(res)
    assert len(env.client.calls) == 1  # no retry
    assert FAKE_KEY not in env.logs() and MARKER not in env.logs()


def test_unexpected_error_is_a_plain_500(
    repo: Repository, tmp_path: Path, caplog: pytest.LogCaptureFixture  # noqa: F811
) -> None:
    def broken_head(_: Path) -> str:
        raise RuntimeError(f"internal detail {MARKER} {FAKE_KEY}")

    env = Env(repo, tmp_path, head_reader=broken_head)
    with caplog.at_level(logging.INFO):
        res = env.check(with_marker())
    assert res.status_code == 500 and res.json()["code"] == "internal"
    assert res.headers["x-request-id"] in res.json()["detail"]
    assert_safe(res)
    assert MARKER not in caplog.text and FAKE_KEY not in caplog.text
    assert "Traceback" not in caplog.text and '"error": "RuntimeError"' in caplog.text


def test_request_log_is_metadata_only(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="contextguard.api"):
        res = env.check(with_marker())
    [line] = [r.getMessage() for r in caplog.records if r.name == "contextguard.api"]
    entry = json.loads(line)
    assert entry == {
        "request_id": res.headers["x-request-id"],
        "method": "POST",
        "path": "/api/check",
        "status": 200,
        "ms": entry["ms"],
    }
    assert MARKER not in env.logs() and "select(Coupon)" not in env.logs()


def test_key_never_appears_in_any_response_or_log(
    repo: Repository, tmp_path: Path, caplog: pytest.LogCaptureFixture  # noqa: F811
) -> None:
    texts = []
    with caplog.at_level(logging.DEBUG):
        for client in (
            FakeClient(response([good_finding()])),
            FakeClient(error=_status_error(anthropic.BadRequestError, 400)),  # message holds key
            FakeClient(error=_status_error(anthropic.AuthenticationError, 401)),
        ):
            env = Env(repo, tmp_path, client=client)
            for res in (
                env.http.get("/api/health"),
                env.http.get("/api/repos"),
                env.http.get("/api/rules"),
                env.check(),
                env.check(""),
            ):
                texts.append(res.text + json.dumps(dict(res.headers)))
    texts += [env.logs(), caplog.text]
    for text in texts:
        assert FAKE_KEY not in text


# ---- POST /api/decisions ----------------------------------------------------


def test_accept_and_dismiss_are_appended_to_the_log(env: Env) -> None:
    check_id = env.check().json()["check_id"]
    res = env.http.post(
        "/api/decisions", json={"check_id": check_id, "finding_index": 0, "decision": "accept"}
    )
    assert res.status_code == 200
    assert res.json() == {
        "status": "saved", "check_id": check_id, "finding_index": 0, "decision": "accept",
    }
    res = env.http.post(
        "/api/decisions",
        json={"check_id": check_id, "finding_index": 0, "decision": "dismiss",
              "reason": "  Legacy module, known exception.  "},
    )
    assert res.status_code == 200
    lines = [json.loads(x) for x in env.decisions_log.read_text(encoding="utf-8").splitlines()]
    assert [(e["decision"], e["rule_id"], e["reason"]) for e in lines] == [
        ("accept", "Q1", None),
        ("dismiss", "Q1", "Legacy module, known exception."),
    ]
    assert all(e["check_id"] == check_id and e["repo"] == "demo" for e in lines)


def test_undo_is_logged_as_its_own_line(env: Env) -> None:
    check_id = env.check().json()["check_id"]
    for body in ({"decision": "dismiss", "reason": "Known exception"}, {"decision": "undo"}):
        res = env.http.post(
            "/api/decisions", json={"check_id": check_id, "finding_index": 0, **body}
        )
        assert res.status_code == 200 and res.json()["decision"] == body["decision"]
    lines = [json.loads(x) for x in env.decisions_log.read_text(encoding="utf-8").splitlines()]
    assert [(e["decision"], e["rule_id"], e["reason"]) for e in lines] == [
        ("dismiss", "Q1", "Known exception"),
        ("undo", "Q1", None),
    ]


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_dismiss_without_reason_is_422(env: Env, reason: str | None) -> None:
    check_id = env.check().json()["check_id"]
    body: dict[str, Any] = {"check_id": check_id, "finding_index": 0, "decision": "dismiss"}
    if reason is not None:
        body["reason"] = reason
    res = env.http.post("/api/decisions", json=body)
    assert res.status_code == 422
    assert "A reason is required to dismiss a finding." in res.json()["detail"]
    assert not env.decisions_log.exists()


def test_decision_needs_a_known_check_and_finding(env: Env) -> None:
    res = env.http.post(
        "/api/decisions", json={"check_id": "a" * 32, "finding_index": 0, "decision": "accept"}
    )
    assert res.status_code == 404 and res.json()["code"] == "unknown_check"
    check_id = env.check().json()["check_id"]
    for body in (
        {"check_id": check_id, "finding_index": 1, "decision": "accept"},
        {"check_id": check_id, "finding_index": -1, "decision": "accept"},
        {"check_id": check_id, "finding_index": 0, "decision": "maybe"},
        {"check_id": "not-an-id", "finding_index": 0, "decision": "accept"},
    ):
        assert env.http.post("/api/decisions", json=body).status_code == 422
    assert not env.decisions_log.exists()


# ---- startup ----------------------------------------------------------------


def test_start_command_binds_to_localhost_only(
    repo: Repository,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[dict[str, Any]] = []
    services = Services(
        repos={"demo": RepoService(repo, FakeSearcher())}, settings=SETTINGS, client=FakeClient()
    )
    monkeypatch.setattr(api_main, "load_services", lambda: services)
    monkeypatch.setattr(api_main.uvicorn, "run", lambda app, **kw: calls.append(kw))
    assert api_main.main([]) == 0
    [kw] = calls
    assert kw["host"] == "127.0.0.1" and kw["port"] == 8000
    out = capsys.readouterr().out
    assert "demo: 2 rules, index ready, 1 chunks" in out and FAKE_KEY not in out


def test_load_services_keeps_going_without_index_or_key(
    repo: Repository, tmp_path: Path  # noqa: F811
) -> None:
    services = load_services(tmp_path / "repos", environ={})
    [service] = services.repos.values()
    assert service.name == "demo" and service.searcher is None
    assert service.index_error == "repos/demo/config.json has no 'embedding' section."
    assert services.settings is None
    assert services.settings_error is not None
    assert services.settings_error.startswith("ANTHROPIC_API_KEY is not set")
