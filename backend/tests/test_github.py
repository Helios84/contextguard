"""Tests for the read-only GitHub pull request input (backend.github and the API).

No test uses the network: a fake transport answers in place of api.github.com.
The repository is the tiny fictional one of the other API tests, given a
fictional GitHub URL. FAKE_TOKEN must never appear in a response, a log line,
an exception or a repr.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.api.services import RepoService
from backend.config import Repository
from backend.github.client import (
    API_ROOT,
    GitHubClient,
    GitHubError,
    GitHubRepo,
    Response,
    _NoRedirect,
    repo_from_url,
)
from backend.github.scope import scope_diff
from backend.tests.test_api import Env, FakeSearcher
from backend.tests.test_checking import FakeClient, repo, response  # noqa: F401  (repo is a fixture)
from backend.tests.test_diff import SERVICE_DIFF, diff_finding

FAKE_TOKEN = "github_pat_FAKE-test-token-not-a-real-secret-123456"
GH = GitHubRepo("example-org", "shop")
PULLS_PATH = "/repos/example-org/shop/pulls"

README_DIFF = """\
diff --git a/README.md b/README.md
index 1111111..2222222 100644
--- a/README.md
+++ b/README.md
@@ -1 +1,2 @@
 # Shop
+More text.
"""
OUTSIDE_DIFF = """\
diff --git a/tools/lint.py b/tools/lint.py
index 1111111..2222222 100644
--- a/tools/lint.py
+++ b/tools/lint.py
@@ -1 +1,2 @@
 import os
+import sys
"""
TEST_DIFF = """\
diff --git a/shop/gift/tests/test_service.py b/shop/gift/tests/test_service.py
new file mode 100644
index 0000000..2222222
--- /dev/null
+++ b/shop/gift/tests/test_service.py
@@ -0,0 +1,1 @@
+def test_gift(): ...
"""
DELETED_DIFF = """\
diff --git a/shop/old/service.py b/shop/old/service.py
deleted file mode 100644
index 1111111..0000000
--- a/shop/old/service.py
+++ /dev/null
@@ -1,1 +0,0 @@
-x = 1
"""
BINARY_DIFF = """\
diff --git a/shop/logo.py b/shop/logo.py
index 1111111..2222222 100644
Binary files a/shop/logo.py and b/shop/logo.py differ
"""
PR_DIFF = README_DIFF + SERVICE_DIFF + OUTSIDE_DIFF + TEST_DIFF + DELETED_DIFF + BINARY_DIFF


def pull_json(number: int, **changes: Any) -> dict[str, Any]:
    item = {
        "number": number,
        "title": f"Change number {number}",
        "user": {"login": "example-dev"},
        "state": "open",
        "merged_at": None,
        "draft": False,
        "updated_at": "2026-11-30T10:00:00Z",
        "html_url": f"https://github.com/example-org/shop/pull/{number}",
        "base": {"ref": "main"},
        "head": {"sha": "f" * 40},
        "changed_files": 6,
        "additions": 9,
        "deletions": 1,
    }
    item.update(changes)
    return item


class FakeGitHub:
    """Answers GETs like api.github.com. `diffs` maps a pull number to its diff;
    `status` forces one answer for every request."""

    def __init__(self, diffs: dict[int, str] | None = None, status: Response | None = None,
                 error: Exception | None = None) -> None:
        self.diffs = diffs if diffs is not None else {7: PR_DIFF}
        self.status = status
        self.error = error
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: dict[str, str], timeout: float) -> Response:
        self.calls.append((url, dict(headers)))
        assert url.startswith(API_ROOT + "/repos/example-org/shop/pulls") and timeout > 0
        if self.error is not None:
            raise self.error
        if self.status is not None:
            return self.status
        path = url.removeprefix(API_ROOT)
        if path.startswith(PULLS_PATH + "?"):
            body = [pull_json(7), {**pull_json(5), "state": "closed", "merged_at": "2026-11-29T00:00:00Z"}]
            for item in body:
                for key in ("changed_files", "additions", "deletions"):
                    item.pop(key)
            return Response(200, {}, json.dumps(body).encode())
        number = int(path.removeprefix(PULLS_PATH + "/"))
        if number not in self.diffs:
            return Response(404, {}, b'{"message": "Not Found"}')
        if headers["Accept"] == "application/vnd.github.diff":
            return Response(200, {}, self.diffs[number].encode())
        return Response(200, {}, json.dumps(pull_json(number)).encode())


@pytest.fixture()
def gh_repo(repo: Repository) -> Repository:  # noqa: F811
    config = repo.config.model_copy(update={
        "url": "https://github.com/example-org/shop",
        "exclude": ["**/tests/**"],
    })
    return repo.model_copy(update={"config": config})


def make_env(gh_repo: Repository, tmp_path: Path, fake: FakeGitHub | None = None,
             token: str | None = FAKE_TOKEN, **changes: Any) -> tuple[Env, FakeGitHub]:
    fake = fake or FakeGitHub()
    github = GitHubClient(token=token, transport=fake)
    env = Env(gh_repo, tmp_path, repos={"demo": RepoService(gh_repo, FakeSearcher())},
              github=github, **changes)
    return env, fake


def check_pr(env: Env, number: int = 7) -> Any:
    return env.http.post("/api/check", json={"repo": "demo", "pr_number": number})


def assert_no_token(*texts: str) -> None:
    for text in texts:
        assert FAKE_TOKEN not in text


# ---- the client -------------------------------------------------------------------


def test_repo_comes_only_from_a_github_url_in_the_config() -> None:
    assert repo_from_url("https://github.com/polarsource/polar") == GitHubRepo("polarsource", "polar")
    assert repo_from_url("https://github.com/a/b.git") == GitHubRepo("a", "b")
    for bad in (None, "", "https://gitlab.com/a/b", "https://github.com/a/b/c", "https://github.com/a/..",
                "http://github.com/a/b", "https://github.com/a b/c", "https://github.com/a/b?x=1"):
        assert repo_from_url(bad) is None


def test_list_is_cached_and_has_counts_only_with_a_token() -> None:
    fake = FakeGitHub()
    clock = [1000.0]
    client = GitHubClient(token=None, transport=fake, clock=lambda: clock[0])
    pulls = client.list_pulls(GH)
    assert [p["number"] for p in pulls] == [7, 5]
    assert pulls[1]["state"] == "merged" and pulls[0]["author"] == "example-dev"
    assert pulls[0]["changed_files"] is None  # no token: no extra request per pull request
    assert len(fake.calls) == 1 and "Authorization" not in fake.calls[0][1]
    assert "state=all&sort=updated&direction=desc&per_page=20" in fake.calls[0][0]
    client.list_pulls(GH)
    assert len(fake.calls) == 1  # cached
    clock[0] += 181
    client.list_pulls(GH)
    assert len(fake.calls) == 2  # the cache expired

    fake = FakeGitHub(diffs={7: PR_DIFF, 5: README_DIFF})
    client = GitHubClient(token=FAKE_TOKEN, transport=fake)
    pulls = client.list_pulls(GH)
    assert (pulls[0]["changed_files"], pulls[0]["additions"], pulls[0]["deletions"]) == (6, 9, 1)
    assert len(fake.calls) == 3  # the list, then one request per pull request
    assert all(h["Authorization"] == f"Bearer {FAKE_TOKEN}" for _, h in fake.calls)
    assert all(h["Accept"] == "application/vnd.github+json" for _, h in fake.calls)
    assert FAKE_TOKEN not in repr(client)


def test_diff_is_fetched_as_a_diff_and_cached() -> None:
    fake = FakeGitHub()
    client = GitHubClient(transport=fake)
    assert client.get_diff(GH, 7) == PR_DIFF
    assert client.get_diff(GH, 7) == PR_DIFF
    assert len(fake.calls) == 1
    assert fake.calls[0][1]["Accept"] == "application/vnd.github.diff"
    assert fake.calls[0][0] == API_ROOT + PULLS_PATH + "/7"


@pytest.mark.parametrize(
    ("answer", "error", "kind"),
    [
        (Response(404, {}, b"{}"), None, "not_found"),
        (Response(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1800000000"}, b""), None,
         "rate_limited"),
        (Response(429, {"retry-after": "60"}, b""), None, "rate_limited"),
        (Response(406, {}, b""), None, "too_large"),
        (Response(401, {}, b""), None, "refused"),
        (Response(301, {"location": "https://elsewhere.example/x"}, b""), None, "refused"),
        (Response(500, {}, b"internal " + FAKE_TOKEN.encode()), None, "refused"),
        (None, TimeoutError(), "timeout"),
        (None, OSError("connection refused " + FAKE_TOKEN), "network"),
    ],
)
def test_github_failures_become_fixed_safe_errors(answer: Response | None, error: Exception | None,
                                                  kind: str) -> None:
    client = GitHubClient(token=FAKE_TOKEN, transport=FakeGitHub(status=answer, error=error),
                          clock=lambda: 1_799_999_940.0)
    with pytest.raises(GitHubError) as info:
        client.get_pull(GH, 7)
    assert info.value.kind == kind
    assert_no_token(str(info.value), repr(info.value), str(info.value.__cause__))
    assert "internal" not in str(info.value)  # a GitHub error body is never repeated
    if kind == "rate_limited":
        assert info.value.reset_at == "2027-01-15T08:00:00+00:00"


def test_redirects_are_never_followed() -> None:
    assert _NoRedirect().redirect_request() is None


# ---- the scope filter -------------------------------------------------------------------


def test_scope_keeps_only_python_files_inside_the_include_folders(gh_repo: Repository) -> None:
    scoped = scope_diff(PR_DIFF, gh_repo.config)
    assert [(f.path, f.status, f.added_lines) for f in scoped.files] == [("shop/gift/service.py", "modified", 3)]
    assert {(s.path, s.reason) for s in scoped.skipped} == {
        ("README.md", "not a Python file"),
        ("tools/lint.py", "outside shop/"),
        ("shop/gift/tests/test_service.py",
         "excluded by the repository config (tests, migrations or generated code)"),
        ("shop/old/service.py", "deleted file"),
        ("shop/logo.py", "binary file"),
    }
    assert scoped.text == SERVICE_DIFF
    assert not scoped.empty and not scoped.too_large
    assert scoped.sizes()["added_lines"] == 3
    assert scope_diff(README_DIFF + OUTSIDE_DIFF, gh_repo.config).empty


# ---- the API ----------------------------------------------------------------------------


def test_list_endpoint(gh_repo: Repository, tmp_path: Path) -> None:
    env, fake = make_env(gh_repo, tmp_path, token=None)
    res = env.http.get("/api/github/pulls?repo=demo")
    assert res.status_code == 200
    data = res.json()
    assert data["github_repo"] == "example-org/shop" and data["counts_included"] is False
    assert [p["number"] for p in data["pulls"]] == [7, 5]
    assert set(data["pulls"][0]) >= {"number", "title", "author", "state", "updated_at", "changed_files",
                                     "additions", "deletions", "html_url"}


def test_only_configured_repositories_with_a_github_url(repo: Repository, gh_repo: Repository,  # noqa: F811
                                                        tmp_path: Path) -> None:
    env, fake = make_env(gh_repo, tmp_path)
    for query in ("?repo=other", "?repo=polarsource/polar", "?repo=..%2Fx"):
        res = env.http.get("/api/github/pulls" + query)
        assert res.status_code == 422, query
    res = env.http.post("/api/check", json={"repo": "other", "pr_number": 7})
    assert res.status_code == 422
    no_url = Env(repo, tmp_path / "b", github=GitHubClient(transport=fake))
    assert no_url.http.get("/api/github/pulls?repo=demo").json()["code"] == "no_github_url"
    assert fake.calls == []  # nothing was requested from GitHub
    for bad in (0, -1, 10_000_001):
        assert env.http.post("/api/check", json={"repo": "demo", "pr_number": bad}).status_code == 422
    assert env.http.post("/api/check", json={"repo": "demo", "pr_number": 7, "diff": "x"}).status_code == 422


def test_preview_lists_the_files_a_check_covers(gh_repo: Repository, tmp_path: Path) -> None:
    env, _ = make_env(gh_repo, tmp_path)
    res = env.http.get("/api/github/pulls/7?repo=demo")
    assert res.status_code == 200
    data = res.json()
    assert data["pull"]["number"] == 7 and data["pull"]["base_ref"] == "main"
    assert data["files"] == [{"path": "shop/gift/service.py", "status": "modified", "added_lines": 3,
                              "removed_lines": 0}]
    assert len(data["out_of_scope"]) == 5
    assert data["empty"] is False and data["too_large"] is False
    assert data["sizes"]["limit_lines"] == 400
    assert "pinned commit" in data["base_mismatch_note"] and "main" in data["base_mismatch_note"]
    assert_no_token(res.text)
    assert env.http.get("/api/github/pulls/99?repo=demo").status_code == 404


def test_check_of_a_pull_request_runs_the_diff_check_on_the_in_scope_files(
    gh_repo: Repository, tmp_path: Path
) -> None:
    model = FakeClient(response([diff_finding()]))
    env, fake = make_env(gh_repo, tmp_path, client=model)
    res = check_pr(env)
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(model.calls) == 1  # one model call, as for a pasted diff
    prompt = model.calls[0]["messages"][0]["content"]
    assert "shop/gift/service.py" in prompt
    assert "README.md" not in prompt and "tools/lint.py" not in prompt and "test_service" not in prompt
    assert [f["path"] for f in data["files"]] == ["shop/gift/service.py"]
    assert data["findings"][0]["path"] == "shop/gift/service.py"
    assert data["pull_request"]["number"] == 7 and data["pull_request"]["github_repo"] == "example-org/shop"
    assert data["base_mismatch_note"] and len(data["out_of_scope"]) == 5
    log = env.logs()
    entry = json.loads(log.splitlines()[0])
    assert entry["pr_number"] == 7 and entry["pr_repo"] == "example-org/shop" and entry["repo"] == "demo"
    assert "session.execute" not in log  # no code in the log
    assert_no_token(res.text, log)
    # The preview and the check share the cached pull request and diff.
    env.http.get("/api/github/pulls/7?repo=demo")
    assert len(fake.calls) == 2


def test_empty_scope_and_too_large_make_no_model_call(gh_repo: Repository, tmp_path: Path) -> None:
    big = SERVICE_DIFF.replace("@@ -10,6 +10,9 @@", "@@ -10,6 +10,409 @@").rstrip("\n") + "\n" + "+x = 1\n" * 400
    model = FakeClient(response([]))
    env, _ = make_env(gh_repo, tmp_path, FakeGitHub(diffs={3: README_DIFF + TEST_DIFF, 4: big}), client=model)
    res = check_pr(env, 3)
    assert res.status_code == 422 and res.json()["code"] == "empty_scope"
    assert "No model call was made" in res.json()["detail"]
    res = check_pr(env, 4)
    assert res.status_code == 413 and res.json()["code"] == "too_large"
    assert res.json()["sizes"]["lines"] > 400
    assert model.calls == []
    assert env.http.get("/api/github/pulls/4?repo=demo").json()["too_large"] is True


@pytest.mark.parametrize(
    ("fake", "status", "code"),
    [
        (FakeGitHub(diffs={}), 404, "github_not_found"),
        (FakeGitHub(status=Response(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1800000000"},
                                    b"")), 429, "github_rate_limited"),
        (FakeGitHub(error=TimeoutError()), 504, "github_timeout"),
        (FakeGitHub(error=OSError("down")), 502, "github_network"),
        (FakeGitHub(status=Response(406, {}, b"")), 413, "github_too_large"),
    ],
)
def test_github_errors_map_to_http_status(gh_repo: Repository, tmp_path: Path, fake: FakeGitHub,
                                          status: int, code: str) -> None:
    model = FakeClient(response([]))
    env, _ = make_env(gh_repo, tmp_path, fake, client=model)
    for res in (check_pr(env), env.http.get("/api/github/pulls/7?repo=demo")):
        assert res.status_code == status and res.json()["code"] == code
        assert_no_token(res.text)
        if status == 429:
            assert res.json()["reset_at"] == "2027-01-15T08:00:00+00:00"
    assert model.calls == []


def test_without_a_model_no_github_request_is_spent(gh_repo: Repository, tmp_path: Path) -> None:
    env, fake = make_env(gh_repo, tmp_path, settings=None, client=None, settings_error="No key.")
    assert check_pr(env).status_code == 503
    assert fake.calls == []
