"""Load repository configs and rules from repos/<name>/.

Each target repository is one folder under repos/ holding two files:
config.json (where the clone is and what to index) and rules.json
(the project conventions to check). Nothing here knows about any
specific repository; adding a project means adding a folder.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.indexing.chunking import ChunkKind

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPOS_DIR = PROJECT_ROOT / "repos"
ENV_FILE = PROJECT_ROOT / ".env"
DATA_DIR = PROJECT_ROOT / "data"
INDEX_DIR = DATA_DIR / "index"
MODELS_DIR = DATA_DIR / "models"


def load_env(env_file: Path = ENV_FILE) -> None:
    """Put the variables from a .env file into os.environ.

    Variables already set in the real environment win. Values are never
    printed or logged; a missing file is fine.
    """
    load_dotenv(env_file, override=False)


load_env()

CONFIG_FILE = "config.json"
RULES_FILE = "rules.json"


class _Strict(BaseModel):
    """Base model: unknown keys are errors, so typos in JSON are caught."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EmbeddingConfig(_Strict):
    """The sentence-transformers model used to index and search a repository."""

    model: str = Field(min_length=1, description="Hugging Face model id.")
    revision: str = Field(
        pattern=r"^[0-9a-f]{40}$", description="Pinned model commit on Hugging Face."
    )
    max_seq_length: int = Field(
        ge=16, le=8192, description="Tokens per chunk; longer chunks are truncated."
    )


class RepoConfig(_Strict):
    """Contents of repos/<name>/config.json."""

    name: str = Field(min_length=1)
    label: str = Field(min_length=1)
    url: str | None = None
    license: str | None = None
    path: str = Field(min_length=1, description="Default path to the local clone.")
    path_env: str | None = Field(
        default=None,
        description="Environment variable that, when set, overrides `path`.",
    )
    pinned_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    include: list[str] = Field(min_length=1)
    exclude: list[str] = Field(default_factory=list)
    embedding: EmbeddingConfig | None = Field(
        default=None, description="Required to build or search the code index."
    )

    def path_override(self, environ: Mapping[str, str] | None = None) -> str:
        """The clone path set in the override variable, or "" when unset or blank."""
        env = os.environ if environ is None else environ
        return env.get(self.path_env, "").strip() if self.path_env else ""

    def clone_path(self, environ: Mapping[str, str] | None = None) -> Path:
        """Path to the clone, taking the override variable into account.

        A relative default `path` is read from the project root, so it points
        to the same folder whatever the current directory is. An override from
        the environment is used as given.
        """
        override = self.path_override(environ)
        if override:
            return Path(override).expanduser()
        path = Path(self.path).expanduser()
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


class RuleExample(_Strict):
    """A place in the target repository where the rule is followed."""

    file: str = Field(min_length=1, description="Path relative to the repository root.")
    line: int = Field(ge=1)
    note: str | None = None


class ViolationSignals(_Strict):
    """Simple static signs that a piece of code breaks the rule itself.

    A chunk matches when its path matches one of `paths` (every path when
    empty), its kind is one of `chunk_kinds` (every kind when empty), and at
    least one of `patterns` is found in its text. Patterns are Python regular
    expressions with ^ and $ matching at each line. Signals are meant to be
    conservative: missing a violation is better than flagging good code.
    """

    note: str | None = Field(default=None, description="What the signals look for, for humans.")
    paths: list[str] = Field(default_factory=list, description="Globs, e.g. **/service.py.")
    patterns: list[str] = Field(min_length=1)
    chunk_kinds: list[ChunkKind] = Field(default_factory=list)

    @field_validator("paths")
    @classmethod
    def _paths_not_blank(cls, paths: list[str]) -> list[str]:
        if any(not p.strip() for p in paths):
            raise ValueError("a path glob is empty")
        return paths

    @field_validator("patterns")
    @classmethod
    def _patterns_compile(cls, patterns: list[str]) -> list[str]:
        for p in patterns:
            try:
                compiled = re.compile(p, re.MULTILINE)
            except re.error as exc:
                raise ValueError(f"pattern {p!r} is not a valid regular expression: {exc}") from None
            if compiled.search("") is not None:
                raise ValueError(f"pattern {p!r} matches empty text, so it would match everything")
        return patterns


class Rule(_Strict):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source: str = Field(min_length=1)
    examples: list[RuleExample] = Field(min_length=1)
    known_exceptions: str | None = None
    violation_signals: ViolationSignals | None = Field(
        default=None,
        description="Retrieved chunks matching these are never shown as evidence.",
    )


class RulesFile(_Strict):
    """Contents of repos/<name>/rules.json."""

    repository: str = Field(min_length=1)
    pinned_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    note: str | None = None
    rules: list[Rule] = Field(min_length=1)


class Repository(BaseModel):
    """A loaded repository: its config, its rules and the resolved clone path."""

    config: RepoConfig
    rules: RulesFile
    clone_path: Path


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def list_repositories(repos_dir: Path = REPOS_DIR) -> list[str]:
    """Names of all folders under repos_dir that contain a config.json."""
    if not repos_dir.is_dir():
        return []
    return sorted(
        p.name for p in repos_dir.iterdir() if p.is_dir() and (p / CONFIG_FILE).is_file()
    )


def repository_dir(name: str, repos_dir: Path = REPOS_DIR) -> Path:
    """Folder of one repository. Only names from list_repositories are accepted."""
    available = list_repositories(repos_dir)
    if name not in available:
        listed = ", ".join(available) or "none"
        raise KeyError(f"Unknown repository {name!r}. Available: {listed}.")
    return repos_dir / name


def load_config(name: str, repos_dir: Path = REPOS_DIR) -> RepoConfig:
    config = RepoConfig.model_validate(read_json(repository_dir(name, repos_dir) / CONFIG_FILE))
    if config.name != name:
        raise ValueError(
            f"config.json name {config.name!r} does not match its folder name {name!r}."
        )
    return config


def load_rules(name: str, repos_dir: Path = REPOS_DIR) -> RulesFile:
    return RulesFile.model_validate(read_json(repository_dir(name, repos_dir) / RULES_FILE))


def load_repository(
    name: str,
    repos_dir: Path = REPOS_DIR,
    environ: Mapping[str, str] | None = None,
) -> Repository:
    """Load config and rules for one repository by its folder name."""
    config = load_config(name, repos_dir)
    rules = load_rules(name, repos_dir)
    return Repository(config=config, rules=rules, clone_path=config.clone_path(environ))
