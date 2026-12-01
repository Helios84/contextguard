"""A small read-only GitHub REST client: list pull requests, read one, fetch its diff.

GET requests only, to api.github.com, for repositories named in a repository's
config.json ("url": "https://github.com/<owner>/<name>"). URLs are built from
that config and an integer pull request number, never from free user text.

- An optional GITHUB_TOKEN from .env is sent as a Bearer header. It is never
  logged, never put in an error message and never returned to the caller.
  Without it the public API is used (a lower rate limit).
- One attempt per request, with a timeout; no retry loops. Redirects are not
  followed, so the token can never be forwarded to another address.
- Error messages are fixed sentences: a GitHub error body is never repeated.
- The pull request list, each pull request and its diff are cached in memory
  for a few minutes to save rate limit.
"""

from __future__ import annotations

import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

API_ROOT = "https://api.github.com"
TOKEN_VAR = "GITHUB_TOKEN"
TIMEOUT_SECONDS = 15.0
LIST_SIZE = 20
CACHE_SECONDS = 180.0
MAX_RESPONSE_BYTES = 5_000_000  # a larger diff is refused before it is read in full
USER_AGENT = "ContextGuard (read-only pull request checks)"

_URL = re.compile(r"^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})/?$")

ErrorKind = Literal["not_found", "rate_limited", "timeout", "network", "too_large", "refused"]


class GitHubError(Exception):
    """A failure with a fixed, safe message. reset_at is set for a rate limit."""

    def __init__(self, kind: ErrorKind, message: str, reset_at: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.reset_at = reset_at


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    name: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


def repo_from_url(url: str | None) -> GitHubRepo | None:
    """The owner and name in a config.json "url", or None if it is not a GitHub URL."""
    match = _URL.match(url or "")
    if not match or match.group(2) in (".", ".."):
        return None
    return GitHubRepo(match.group(1), match.group(2).removesuffix(".git"))


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes


# A transport sends one GET and returns the response, or raises TimeoutError /
# OSError. Tests pass a fake one; the default uses urllib.
Transport = Callable[[str, Mapping[str, str], float], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the 3xx response is returned as an HTTPError instead


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> Response:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with _OPENER.open(request, timeout=timeout) as answer:
            body = answer.read(MAX_RESPONSE_BYTES + 1)
            return Response(answer.status, {k.lower(): v for k, v in answer.headers.items()}, body)
    except urllib.error.HTTPError as exc:
        return Response(exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, b"")
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise TimeoutError() from None
        raise OSError() from None


def _reset_time(headers: Mapping[str, str], now: float) -> str | None:
    """When the rate limit resets, as an ISO time in UTC."""
    reset = headers.get("x-ratelimit-reset", "")
    retry = headers.get("retry-after", "")
    when: float | None = None
    if reset.isdigit():
        when = float(reset)
    elif retry.isdigit():
        when = now + float(retry)
    if when is None:
        return None
    return datetime.fromtimestamp(when, UTC).isoformat(timespec="seconds")


def _is_rate_limit(response: Response) -> bool:
    if response.status not in (403, 429):
        return False
    h = response.headers
    return h.get("x-ratelimit-remaining") == "0" or "retry-after" in h or response.status == 429


class _Cache:
    def __init__(self, seconds: float, clock: Callable[[], float]) -> None:
        self._items: dict[Any, tuple[float, Any]] = {}
        self._seconds = seconds
        self._clock = clock
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any:
        with self._lock:
            item = self._items.get(key)
            if item is None or self._clock() - item[0] > self._seconds:
                return None
            return item[1]

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            self._items[key] = (self._clock(), value)
            if len(self._items) > 500:  # keep the cache small
                oldest = min(self._items, key=lambda k: self._items[k][0])
                del self._items[oldest]


def _pull_summary(item: Mapping[str, Any]) -> dict[str, Any]:
    """The fields the interface shows, from a list item or a single pull request."""
    state = "merged" if item.get("merged_at") else str(item.get("state", ""))
    base = item.get("base") or {}
    head = item.get("head") or {}
    return {
        "number": int(item["number"]),
        "title": str(item.get("title", "")),
        "author": str((item.get("user") or {}).get("login", "")),
        "state": state,
        "draft": bool(item.get("draft", False)),
        "updated_at": item.get("updated_at"),
        "html_url": str(item.get("html_url", "")),
        "base_ref": base.get("ref"),
        "head_sha": head.get("sha"),
        # Only a single pull request carries these; a list item does not.
        "changed_files": item.get("changed_files"),
        "additions": item.get("additions"),
        "deletions": item.get("deletions"),
    }


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        transport: Transport = urllib_transport,
        clock: Callable[[], float] = time.time,
        timeout: float = TIMEOUT_SECONDS,
        cache_seconds: float = CACHE_SECONDS,
    ) -> None:
        self._token = (token or "").strip() or None
        self._transport = transport
        self._clock = clock
        self._timeout = timeout
        self._cache = _Cache(cache_seconds, clock)

    @property
    def has_token(self) -> bool:
        return self._token is not None

    def __repr__(self) -> str:  # never show the token
        return f"GitHubClient(token={'set' if self._token else 'none'})"

    # ---- requests -----------------------------------------------------------------

    def _get(self, path: str, accept: str) -> Response:
        headers = {
            "Accept": accept,
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = self._transport(API_ROOT + path, headers, self._timeout)
        except TimeoutError:
            raise GitHubError("timeout", "GitHub did not answer in time. Try again later.") from None
        except OSError:
            raise GitHubError("network", "GitHub could not be reached from the backend.") from None
        if response.status == 200:
            if len(response.body) > MAX_RESPONSE_BYTES:
                raise GitHubError("too_large", "GitHub sent more than the backend reads at once.")
            return response
        if _is_rate_limit(response):
            reset = _reset_time(response.headers, self._clock())
            hint = "" if self._token else " Adding a GITHUB_TOKEN to .env raises the limit."
            raise GitHubError("rate_limited", "The GitHub rate limit is used up." + hint, reset)
        if response.status == 404:
            raise GitHubError("not_found", "GitHub has no such pull request in this repository.")
        if response.status == 406:  # GitHub cannot produce the diff (too many files or lines)
            raise GitHubError("too_large", "GitHub cannot produce a diff this large.")
        if response.status == 401:
            raise GitHubError("refused", "GitHub refused the token in GITHUB_TOKEN. Check or remove it.")
        if 300 <= response.status < 400:
            raise GitHubError("refused", "GitHub answered with a redirect, which the backend does not follow.")
        raise GitHubError("refused", f"GitHub answered with status {response.status}.")

    def _json(self, path: str) -> Any:
        response = self._get(path, "application/vnd.github+json")
        try:
            return json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise GitHubError("refused", "GitHub sent an answer that could not be read.") from None

    # ---- the three reads ------------------------------------------------------------

    def list_pulls(self, repo: GitHubRepo) -> list[dict[str, Any]]:
        """Open and recently closed pull requests, most recently updated first."""
        key = ("list", repo.full_name)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        items = self._json(
            f"/repos/{repo.owner}/{repo.name}/pulls"
            f"?state=all&sort=updated&direction=desc&per_page={LIST_SIZE}"
        )
        if not isinstance(items, list):
            raise GitHubError("refused", "GitHub sent an answer that could not be read.")
        pulls = [_pull_summary(item) for item in items if isinstance(item, dict) and "number" in item]
        # With a token there is rate limit to spare: add the file and line counts,
        # which only the single-pull-request endpoint has (cached per pull request).
        if self._token:
            pulls = [self._with_counts(repo, pull) for pull in pulls]
        self._cache.put(key, pulls)
        return pulls

    def _with_counts(self, repo: GitHubRepo, pull: dict[str, Any]) -> dict[str, Any]:
        try:
            full = self.get_pull(repo, pull["number"], updated_at=pull["updated_at"])
        except GitHubError as exc:
            if exc.kind == "rate_limited":
                raise
            return pull
        return {**pull, **{k: full[k] for k in ("changed_files", "additions", "deletions")}}

    def get_pull(self, repo: GitHubRepo, number: int, updated_at: str | None = None) -> dict[str, Any]:
        key = ("pull", repo.full_name, number, updated_at)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        item = self._json(f"/repos/{repo.owner}/{repo.name}/pulls/{int(number)}")
        if not isinstance(item, dict) or "number" not in item:
            raise GitHubError("refused", "GitHub sent an answer that could not be read.")
        pull = _pull_summary(item)
        self._cache.put(key, pull)
        return pull

    def get_diff(self, repo: GitHubRepo, number: int) -> str:
        key = ("diff", repo.full_name, number)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        response = self._get(
            f"/repos/{repo.owner}/{repo.name}/pulls/{int(number)}", "application/vnd.github.diff"
        )
        text = response.body.decode("utf-8", errors="replace")
        self._cache.put(key, text)
        return text
