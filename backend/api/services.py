"""Everything the API needs, loaded once at startup.

Configs and rules for every folder under repos/, the embedding model and
FAISS index of each repository, and the model client. A repository whose
index cannot be loaded is still listed; it only cannot run checks with
retrieval until the index is built. A missing key or model name does not stop
the server either; checks then answer with a clear 503.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from backend.checking.model import (
    MODEL_VAR,
    Client,
    ModelCallError,
    Settings,
    load_settings,
    make_client,
)
from backend.checking.pipeline import CHECK_LOG, HeadReader
from backend.config import DATA_DIR, REPOS_DIR, Repository, list_repositories, load_repository
from backend.github.client import TOKEN_VAR, GitHubClient
from backend.indexing.search import Searcher, SearchError, open_searcher
from backend.validate_config import read_git_head

DECISIONS_LOG = DATA_DIR / "logs" / "decisions.jsonl"


@dataclass
class RepoService:
    repository: Repository
    searcher: Searcher | None = None
    index_error: str | None = None  # why the index is not ready, one safe line

    @property
    def name(self) -> str:
        return self.repository.config.name

    @property
    def index_ready(self) -> bool:
        return self.searcher is not None


@dataclass
class Services:
    repos: dict[str, RepoService]  # in folder order; the first is the default
    settings: Settings | None
    client: Client | None
    settings_error: str | None = None
    model_name: str | None = None  # shown in /api/health even when the key is missing
    head_reader: HeadReader = read_git_head
    check_log: Path | None = CHECK_LOG
    decisions_log: Path = DECISIONS_LOG
    # Read-only GitHub access for the pull request tab; None turns it off.
    github: GitHubClient | None = None

    @property
    def default_repo(self) -> str | None:
        return next(iter(self.repos), None)


def load_services(
    repos_dir: Path = REPOS_DIR, environ: Mapping[str, str] | None = None
) -> Services:
    """Load every repository, its index and model, and the model settings.

    A broken config.json or rules.json raises (KeyError, OSError or
    ValueError), so the server does not start with a half-loaded project.
    """
    env = os.environ if environ is None else environ
    repos: dict[str, RepoService] = {}
    for name in list_repositories(repos_dir):
        service = RepoService(load_repository(name, repos_dir, env))
        try:
            service.searcher = open_searcher(name, repos_dir)
        except SearchError as exc:
            service.index_error = str(exc)
        except Exception as exc:  # e.g. an unreadable index file; never fatal
            service.index_error = f"The index could not be loaded ({type(exc).__name__})."
        repos[name] = service

    settings: Settings | None = None
    client: Client | None = None
    settings_error: str | None = None
    try:
        settings = load_settings(env)
        client = make_client(settings)
    except ModelCallError as exc:
        settings_error = str(exc)

    return Services(
        repos=repos,
        settings=settings,
        client=client,
        settings_error=settings_error,
        model_name=env.get(MODEL_VAR, "").strip() or None,
        # The token is optional; it is kept inside the client and never shown.
        github=GitHubClient(token=env.get(TOKEN_VAR)),
    )
