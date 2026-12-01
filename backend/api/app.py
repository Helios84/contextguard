"""The FastAPI app around the checking pipeline.

    GET  /api/health                status of the default (or ?repo=) repository
    GET  /api/repos                 repositories under repos/
    GET  /api/rules                 rules of one repository (?repo=, default the first)
    GET  /api/github/pulls          recent pull requests of the repository's GitHub project
    GET  /api/github/pulls/{n}      one pull request: the files a check would cover, and sizes
    POST /api/check                 check one snippet, one diff or one pull request (pr_number):
                                    one model call, validated findings
    POST /api/decisions             a reviewer's accept / dismiss on one finding, or an undo of it

The GitHub endpoints only read (GET) from api.github.com, only for a repository
whose config.json "url" names a GitHub project; see backend/github/.

Everything is loaded once (see services.py) and passed in, so tests can use
a fake model client and a tiny fictional repository. Error responses are
{"detail": "<one safe line>", "code": "<kind>"}; they never repeat the
submitted code, never hold a stack trace, and never hold the key.

Every app has a random session id, returned by /api/health and with every
check. Decisions can only be saved for checks run in the same session, so
the interface compares the two ids to tell a check restored from an earlier
backend session, instead of sending a decision that would fail.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend.api.safety import SafetyMiddleware
from backend.api.schemas import MAX_PR_NUMBER, CheckRequest, DecisionRequest
from backend.api.services import RepoService, Services
from backend.checking.diff_check import checkable, run_diff_check
from backend.checking.diff_parser import parse_diff
from backend.checking.model import redact
from backend.checking.pipeline import (
    MAX_SNIPPET_BYTES,
    MAX_SNIPPET_LINES,
    CheckError,
    prepare_snippet,
    run_check,
    write_log,
)
from backend.checking.report import as_dict
from backend.checking.schemas import CheckResult
from backend.github.client import GitHubClient, GitHubError, GitHubRepo, repo_from_url
from backend.github.scope import ScopedDiff, scope_diff

# A JSON string can be up to about twice as long as the text it holds (escaped
# quotes, backslashes, tabs and non-ASCII), so the body limit leaves room for
# a snippet or diff at the 20 KB limit plus the other fields.
MAX_BODY_BYTES = 64_000
REMEMBERED_CHECKS = 1000

# HTTP status per failure reason (CheckError.reason / ModelCallError.reason).
# A model failure is the backend's problem, not the caller's, so it is a 5xx:
# 502 when the Anthropic API refused or failed, 504 when it timed out. A rate
# limit stays 429 so the interface can say "wait and try again".
STATUS_BY_REASON = {
    "input": 422,
    "too_large": 413,
    "unavailable": 503,
    "not_configured": 503,
    "rate_limit": 429,
    "timeout": 504,
}
MODEL_FAILURE_STATUS = 502


class ApiError(Exception):
    def __init__(
        self, status: int, detail: str, code: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.code = code
        self.extra = extra or {}  # e.g. reset_at for a GitHub rate limit, sizes for 413


def _error(status: int, detail: str, code: str, extra: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code, **(extra or {})}, status_code=status)


# HTTP status per GitHubError.kind: a missing pull request stays 404, a rate
# limit 429 (with the reset time), a timeout 504, everything else from GitHub 502.
GITHUB_STATUS = {
    "not_found": 404,
    "rate_limited": 429,
    "timeout": 504,
    "network": 502,
    "too_large": 413,
    "refused": 502,
}


def github_error(exc: GitHubError) -> ApiError:
    extra = {"reset_at": exc.reset_at} if exc.reset_at else None
    return ApiError(GITHUB_STATUS[exc.kind], str(exc), f"github_{exc.kind}", extra)


def base_mismatch_note(config: Any, pull: dict[str, Any]) -> str:
    base = pull.get("base_ref") or "its base branch"
    return (
        f"The index and the reference examples are {config.label}, at the pinned commit "
        f"{config.pinned_commit[:7]}. This pull request targets {base} as it is today, so the "
        "project code shown as evidence can be older than the code the pull request changes."
    )


def _scope_json(scoped: ScopedDiff) -> dict[str, Any]:
    return {
        "files": [
            {"path": f.path, "status": f.status, "added_lines": f.added_lines,
             "removed_lines": f.removed_lines}
            for f in scoped.files
        ],
        "out_of_scope": [{"path": s.path, "reason": s.reason} for s in scoped.skipped],
        "sizes": scoped.sizes(),
        "empty": scoped.empty,
        "too_large": scoped.too_large,
    }


@dataclass(frozen=True)
class _CheckRecord:
    repo: str
    rule_ids: list[str]  # one per finding, in result order


class CheckRegistry:
    """Recent check ids, so a decision can only refer to a real finding."""

    def __init__(self, size: int = REMEMBERED_CHECKS) -> None:
        self._items: OrderedDict[str, _CheckRecord] = OrderedDict()
        self._size = size
        self._lock = threading.Lock()

    def add(self, check_id: str, record: _CheckRecord) -> None:
        with self._lock:
            self._items[check_id] = record
            while len(self._items) > self._size:
                self._items.popitem(last=False)

    def get(self, check_id: str) -> _CheckRecord | None:
        with self._lock:
            return self._items.get(check_id)


def check_response(result: CheckResult, check_id: str, session: str) -> dict[str, Any]:
    """The --json result plus check_id, the backend session, and, on every evidence
    item, the block it cites.

    The block (path, start_line, end_line, lines) lets the interface show the
    cited code with its line numbers without reading the target repository.
    evidence_filtered lists the retrieved candidates the quality filter left
    out: paths, lines, names and the rules they match, never their code.
    """
    data = as_dict(result)
    blocks = {b.evidence_id: b for b in result.evidence}
    for finding in data["findings"]:
        for item in finding["evidence"]:
            block = blocks[item["evidence_id"]]
            item["block"] = {
                "path": block.path,
                "start_line": block.start_line,
                "end_line": block.end_line,
                "lines": block.lines,
            }
    return {"check_id": check_id, "backend_session": session, **data}


def _rule_json(rule: Any) -> dict[str, Any]:
    return {
        "id": rule.id,
        "title": rule.name,
        "description": rule.text,
        "source": rule.source,
        "examples": [e.model_dump() for e in rule.examples],
        "known_exceptions": rule.known_exceptions,
    }


def create_app(services: Services) -> FastAPI:
    app = FastAPI(
        title="ContextGuard API",
        # No /docs page: it would load scripts from a CDN.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # FastAPI's built-in tracing can record request bodies; keep it off.
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.add_middleware(SafetyMiddleware, max_body_bytes=MAX_BODY_BYTES)
    checks = CheckRegistry()
    session = uuid.uuid4().hex  # changes on every backend start

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.detail, exc.code, exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Field names and messages only; FastAPI's default would echo the input.
        problems = []
        for err in exc.errors():
            loc = [str(p) for p in err.get("loc", ()) if p != "body"]
            message = str(err.get("msg", "invalid")).removeprefix("Value error, ").rstrip(".")
            problems.append(f"{'.'.join(loc)}: {message}" if loc else message)
        detail = "The request is not valid: " + "; ".join(problems) + "."
        return _error(422, detail, "invalid_request")

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 400:  # FastAPI could not decode the body
            return _error(422, "The request body is not valid UTF-8 JSON.", "invalid_request")
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error(exc.status_code, detail, "http_error")

    def repo_service(name: str | None) -> RepoService:
        name = name or services.default_repo
        if name is None or name not in services.repos:
            listed = ", ".join(services.repos) or "none"
            raise ApiError(404, f"Unknown repository. Available: {listed}.", "unknown_repo")
        return services.repos[name]

    @app.get("/api/health")
    def health(repo: str | None = None) -> dict[str, Any]:
        service = repo_service(repo)
        config = service.repository.config
        return {
            "status": "ok",
            "repo": config.name,
            "repo_label": config.label,
            "repo_url": config.url,
            "rules_checked": len(service.repository.rules.rules),
            "index_ready": service.index_ready,
            "index_chunks": service.searcher.chunk_count if service.searcher else None,
            "pinned_commit": config.pinned_commit,
            "model": services.model_name,
            "limits": {"snippet_bytes": MAX_SNIPPET_BYTES, "snippet_lines": MAX_SNIPPET_LINES},
            "session": session,
        }

    @app.get("/api/repos")
    def repos() -> dict[str, Any]:
        return {
            "repos": [
                {"name": s.name, "label": s.repository.config.label}
                for s in services.repos.values()
            ]
        }

    @app.get("/api/rules")
    def rules(repo: str | None = None) -> dict[str, Any]:
        service = repo_service(repo)
        loaded = service.repository.rules
        return {
            "repo": service.name,
            "repo_label": service.repository.config.label,
            "repository": loaded.repository,
            "pinned_commit": loaded.pinned_commit,
            "note": loaded.note,
            "rules": [_rule_json(r) for r in loaded.rules],
        }

    # ---- GitHub pull requests (read-only) -------------------------------------------

    def github_target(name: str | None) -> tuple[RepoService, GitHubRepo, GitHubClient]:
        """A configured repository with a GitHub URL; anything else is refused with 422.
        The owner and name come from config.json, never from the request."""
        name = name or services.default_repo
        if name is None or name not in services.repos:
            listed = ", ".join(services.repos) or "none"
            raise ApiError(422, f"Pull requests can be read only for a configured repository "
                           f"({listed}).", "unknown_repo")
        service = services.repos[name]
        target = repo_from_url(service.repository.config.url)
        if target is None:
            raise ApiError(422, f"{name} has no GitHub URL in its config.json, so its pull "
                           "requests cannot be read.", "no_github_url")
        if services.github is None:
            raise ApiError(503, "GitHub access is turned off in this backend.", "github_off")
        return service, target, services.github

    def fetch_pull(
        service: RepoService, target: GitHubRepo, github: GitHubClient, number: int
    ) -> tuple[dict[str, Any], ScopedDiff]:
        try:
            pull = github.get_pull(target, number)
            diff = github.get_diff(target, number)
        except GitHubError as exc:
            raise github_error(exc) from None
        return pull, scope_diff(diff, service.repository.config)

    @app.get("/api/github/pulls")
    def github_pulls(repo: str | None = None) -> dict[str, Any]:
        service, target, github = github_target(repo)
        try:
            pulls = github.list_pulls(target)
        except GitHubError as exc:
            raise github_error(exc) from None
        return {
            "repo": service.name,
            "github_repo": target.full_name,
            # Without a token the list has no file and line counts (they would cost
            # one more request per pull request); picking one shows them.
            "counts_included": github.has_token,
            "scope": service.repository.config.include,
            "pulls": pulls,
        }

    @app.get("/api/github/pulls/{number}")
    def github_pull(number: int, repo: str | None = None) -> dict[str, Any]:
        if not 1 <= number <= MAX_PR_NUMBER:
            raise ApiError(422, "The pull request number is not valid.", "invalid_request")
        service, target, github = github_target(repo)
        pull, scoped = fetch_pull(service, target, github, number)
        return {
            "repo": service.name,
            "github_repo": target.full_name,
            "pull": pull,
            "scope": service.repository.config.include,
            **_scope_json(scoped),
            "base_mismatch_note": base_mismatch_note(service.repository.config, pull),
        }

    # ---- checks -------------------------------------------------------------------------

    @app.post("/api/check")
    def check(body: CheckRequest) -> dict[str, Any]:
        pr: tuple[GitHubRepo, dict[str, Any], ScopedDiff] | None = None
        if body.pr_number is not None:
            service, target, github = github_target(body.repo)
        else:
            service = repo_service(body.repo)
            try:  # refuse bad input before anything else; size limits come first
                if body.diff is not None:
                    checkable(parse_diff(body.diff))
                else:
                    prepare_snippet(body.snippet)
            except CheckError as exc:
                raise ApiError(STATUS_BY_REASON.get(exc.reason, 422), str(exc), exc.reason) from None
        if services.settings is None or services.client is None:
            message = services.settings_error or "The model is not configured."
            raise ApiError(503, message, "not_configured")
        retriever = None
        if body.retrieval:
            if service.searcher is None:
                message = f"The code index of {service.name} is not ready. {service.index_error}"
                raise ApiError(503, message, "index_not_ready")
            retriever = service.searcher.search

        code: str
        log_extra: dict[str, str | int] | None = None
        if body.pr_number is not None:
            pull, scoped = fetch_pull(service, target, github, body.pr_number)
            if scoped.empty:
                raise ApiError(
                    422,
                    f"Pull request #{body.pr_number} adds no lines to Python files inside "
                    f"{', '.join(service.repository.config.include)} (tests and migrations are "
                    "left out), so there is nothing to check. No model call was made.",
                    "empty_scope",
                    {"sizes": scoped.sizes(), "out_of_scope": _scope_json(scoped)["out_of_scope"]},
                )
            if scoped.too_large:
                s = scoped.sizes()
                raise ApiError(
                    413,
                    f"The checked part of pull request #{body.pr_number} has {s['lines']:,} lines "
                    f"and {s['bytes']:,} bytes in {s['files']} files; the limit is "
                    f"{s['limit_lines']:,} lines and {s['limit_bytes']:,} bytes. No model call "
                    "was made.",
                    "too_large",
                    {"sizes": s},
                )
            code = scoped.text
            pr = (target, pull, scoped)
            log_extra = {"pr_number": body.pr_number, "pr_repo": target.full_name}
            try:
                checkable(parse_diff(code))
            except CheckError as exc:
                raise ApiError(STATUS_BY_REASON.get(exc.reason, 422), str(exc), exc.reason) from None
        else:
            code = body.diff if body.diff is not None else body.snippet  # type: ignore[assignment]

        check_id = uuid.uuid4().hex
        try:
            if body.snippet is not None:
                result: CheckResult = run_check(
                    service.repository, code, settings=services.settings, client=services.client,
                    retriever=retriever, head_reader=services.head_reader,
                    log_path=services.check_log, check_id=check_id,
                )
            else:
                result = run_diff_check(
                    service.repository, code, settings=services.settings, client=services.client,
                    retriever=retriever, head_reader=services.head_reader,
                    log_path=services.check_log, check_id=check_id, log_extra=log_extra,
                )
        except CheckError as exc:
            status = STATUS_BY_REASON.get(exc.reason, MODEL_FAILURE_STATUS)
            raise ApiError(status, redact(str(exc), services.settings), exc.reason) from None
        checks.add(check_id, _CheckRecord(service.name, [f.rule_id for f in result.findings]))
        response = check_response(result, check_id, session)
        if pr is not None:
            target, pull, scoped = pr
            response |= {
                "pull_request": {**pull, "github_repo": target.full_name},
                "out_of_scope": _scope_json(scoped)["out_of_scope"],
                "base_mismatch_note": base_mismatch_note(service.repository.config, pull),
            }
        return response

    @app.post("/api/decisions")
    def decisions(body: DecisionRequest) -> dict[str, Any]:
        record = checks.get(body.check_id)
        if record is None:
            raise ApiError(
                404,
                "Unknown check id. Decisions can be saved only for checks run since the "
                "backend started.",
                "unknown_check",
            )
        if body.finding_index >= len(record.rule_ids):
            raise ApiError(
                422,
                f"finding_index {body.finding_index} is out of range "
                f"(the check has {len(record.rule_ids)} findings).",
                "invalid_request",
            )
        entry = {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "check_id": body.check_id,
            "repo": record.repo,
            "finding_index": body.finding_index,
            "rule_id": record.rule_ids[body.finding_index],
            "decision": body.decision,
            "reason": body.reason,
        }
        write_log(services.decisions_log, entry)
        saved = ("check_id", "finding_index", "decision")
        return {"status": "saved", **{k: entry[k] for k in saved}}

    return app
