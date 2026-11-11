"""Tests for backend.config and backend.validate_config.

Every test builds a tiny fake repository in a temporary folder;
the real target clone is never touched.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from backend.config import (
    PROJECT_ROOT,
    list_repositories,
    load_config,
    load_env,
    load_repository,
    load_rules,
)
from backend.validate_config import format_report, read_git_head, validate_repository

COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40


def make_rule(rule_id: str, **overrides: Any) -> dict[str, Any]:
    rule = {
        "id": rule_id,
        "name": f"Rule {rule_id}",
        "text": "Do things the project way.",
        "source": "docs/CONVENTIONS.md",
        "examples": [{"file": "src/app/service.py", "line": 2, "note": "example"}],
    }
    rule.update(overrides)
    return rule


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A fake clone with one three-line source file."""
    root = tmp_path / "clone"
    (root / "src" / "app").mkdir(parents=True)
    (root / "src" / "app" / "service.py").write_text("import os\n\nx = 1\n", encoding="utf-8")
    return root


@pytest.fixture
def repos_dir(tmp_path: Path, clone: Path) -> Path:
    """repos/ with one valid repository called 'demo'."""
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1"), make_rule("R2")])
    return repos


def write_repo(
    repos: Path,
    folder_name: str,
    clone: Path,
    rules: list[dict[str, Any]],
    rules_commit: str = COMMIT,
    **config_overrides: Any,
) -> None:
    folder = repos / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    config = {
        "name": folder_name,
        "label": f"example/{folder_name} — main",
        "path": str(clone),
        "path_env": "DEMO_CLONE_PATH",
        "pinned_commit": COMMIT,
        "include": ["src/"],
        "exclude": ["**/tests/**"],
    }
    config.update(config_overrides)
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    rules_file = {"repository": f"example/{folder_name}", "pinned_commit": rules_commit, "rules": rules}
    (folder / "rules.json").write_text(json.dumps(rules_file), encoding="utf-8")


def at_pinned(_clone: Path) -> str:
    return COMMIT


def rule_report(report, rule_id: str):
    return next(r for r in report.rules if r.rule_id == rule_id)


# --- config loading -------------------------------------------------------


def test_list_repositories_only_folders_with_config(repos_dir: Path, clone: Path) -> None:
    write_repo(repos_dir, "second", clone, rules=[make_rule("R1")])
    (repos_dir / "not-a-repo").mkdir()
    (repos_dir / "README.md").write_text("notes", encoding="utf-8")
    assert list_repositories(repos_dir) == ["demo", "second"]


def test_list_repositories_missing_dir(tmp_path: Path) -> None:
    assert list_repositories(tmp_path / "nope") == []


def test_load_repository(repos_dir: Path, clone: Path) -> None:
    repo = load_repository("demo", repos_dir, environ={})
    assert repo.config.name == "demo"
    assert [r.id for r in repo.rules.rules] == ["R1", "R2"]
    assert repo.clone_path == clone


def test_unknown_repository_is_rejected(repos_dir: Path) -> None:
    with pytest.raises(KeyError, match="Available: demo"):
        load_config("missing", repos_dir)
    with pytest.raises(KeyError):
        load_config("../demo", repos_dir)


def test_clone_path_env_override(repos_dir: Path, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere"
    repo = load_repository("demo", repos_dir, environ={"DEMO_CLONE_PATH": str(other)})
    assert repo.clone_path == other


def test_relative_default_path_is_read_from_project_root(
    tmp_path: Path, clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], path="../sibling-clone")
    monkeypatch.chdir(tmp_path)  # the current directory must not matter
    repo = load_repository("demo", repos, environ={})
    assert repo.clone_path == (PROJECT_ROOT / "../sibling-clone").resolve()
    assert repo.clone_path.is_absolute()


def test_env_override_wins_over_relative_default(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], path="../sibling-clone")
    repo = load_repository("demo", repos, environ={"DEMO_CLONE_PATH": str(clone)})
    assert repo.clone_path == clone


def test_blank_env_override_falls_back_to_default(repos_dir: Path, clone: Path) -> None:
    repo = load_repository("demo", repos_dir, environ={"DEMO_CLONE_PATH": "  "})
    assert repo.clone_path == clone


def test_clone_path_from_env_file(
    repos_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEMO_CLONE_PATH", raising=False)
    from_file = tmp_path / "from-env-file"
    env_file = tmp_path / "test.env"
    env_file.write_text(f"DEMO_CLONE_PATH={from_file}\n", encoding="utf-8")
    load_env(env_file)
    assert load_repository("demo", repos_dir).clone_path == from_file
    monkeypatch.delenv("DEMO_CLONE_PATH")


def test_real_environment_wins_over_env_file(
    repos_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from_shell = tmp_path / "from-shell"
    monkeypatch.setenv("DEMO_CLONE_PATH", str(from_shell))
    env_file = tmp_path / "test.env"
    env_file.write_text(f"DEMO_CLONE_PATH={tmp_path / 'from-env-file'}\n", encoding="utf-8")
    load_env(env_file)
    assert load_repository("demo", repos_dir).clone_path == from_shell


def test_missing_env_file_is_fine(tmp_path: Path) -> None:
    load_env(tmp_path / "does-not-exist.env")


def test_config_name_must_match_folder(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], name="other")
    with pytest.raises(ValueError, match="does not match"):
        load_config("demo", repos)


def test_config_rejects_bad_commit_and_unknown_keys(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], pinned_commit="main")
    with pytest.raises(ValidationError):
        load_config("demo", repos)
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], extra_key=True)
    with pytest.raises(ValidationError):
        load_config("demo", repos)


def test_rules_require_text_fields(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1", text="   ")])
    with pytest.raises(ValidationError):
        load_rules("demo", repos)


# --- validation -----------------------------------------------------------


def test_valid_repository_passes(repos_dir: Path) -> None:
    report = validate_repository("demo", repos_dir, environ={}, head_reader=at_pinned)
    assert report.ok, format_report(report)
    assert [r.rule_id for r in report.rules] == ["R1", "R2"]
    assert "Result: PASS - 2 rules checked, 0 failed" in format_report(report)


def test_missing_clone_fails(repos_dir: Path, tmp_path: Path) -> None:
    env = {"DEMO_CLONE_PATH": str(tmp_path / "missing")}
    report = validate_repository("demo", repos_dir, environ=env, head_reader=at_pinned)
    assert not report.ok
    assert any("does not exist" in c.message for c in report.repo_checks)
    assert all(not r.ok for r in report.rules)


def test_wrong_commit_fails(repos_dir: Path) -> None:
    report = validate_repository(
        "demo", repos_dir, environ={}, head_reader=lambda _clone: OTHER_COMMIT
    )
    assert not report.ok
    assert any(OTHER_COMMIT in c.message and not c.ok for c in report.repo_checks)


def test_unreadable_commit_fails(repos_dir: Path) -> None:
    report = validate_repository("demo", repos_dir, environ={}, head_reader=lambda _clone: None)
    assert not report.ok


def test_rules_pinned_to_different_commit_fails(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1")], rules_commit=OTHER_COMMIT)
    report = validate_repository("demo", repos, environ={}, head_reader=at_pinned)
    assert not report.ok
    assert any("different commits" in c.message for c in report.repo_checks)


def test_duplicate_ids_fail_both_rules(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1"), make_rule("R1"), make_rule("R2")])
    report = validate_repository("demo", repos, environ={}, head_reader=at_pinned)
    assert [r.ok for r in report.rules] == [False, False, True]


def test_missing_fields_reported_per_rule(tmp_path: Path, clone: Path) -> None:
    broken = make_rule("R2")
    del broken["source"]
    broken["name"] = ""
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1"), broken])
    report = validate_repository("demo", repos, environ={}, head_reader=at_pinned)
    assert rule_report(report, "R1").ok
    r2 = rule_report(report, "R2")
    assert not r2.ok
    assert "source" in r2.checks[0].message and "name" in r2.checks[0].message


@pytest.mark.parametrize(
    ("example", "expected"),
    [
        ({"file": "src/app/missing.py", "line": 1}, "file not found"),
        ({"file": "src/app/service.py", "line": 4}, "past the end"),
        ({"file": "src/app/service.py", "line": 0}, "malformed"),
        ({"file": "../outside.py", "line": 1}, "relative to the repository root"),
    ],
)
def test_bad_examples_fail(tmp_path: Path, clone: Path, example: dict, expected: str) -> None:
    (tmp_path / "outside.py").write_text("x = 1\n", encoding="utf-8")
    repos = tmp_path / "repos"
    write_repo(repos, "demo", clone, rules=[make_rule("R1", examples=[example])])
    report = validate_repository("demo", repos, environ={}, head_reader=at_pinned)
    failed = [c.message for c in report.rules[0].checks if not c.ok]
    assert len(failed) == 1 and expected in failed[0]


def test_last_line_is_within_file(tmp_path: Path, clone: Path) -> None:
    repos = tmp_path / "repos"
    example = {"file": "src/app/service.py", "line": 3}
    write_repo(repos, "demo", clone, rules=[make_rule("R1", examples=[example])])
    report = validate_repository("demo", repos, environ={}, head_reader=at_pinned)
    assert report.ok, format_report(report)


def test_unknown_repository_report(repos_dir: Path) -> None:
    report = validate_repository("missing", repos_dir, environ={}, head_reader=at_pinned)
    assert not report.ok
    assert report.rules == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_read_git_head_on_real_git_repo(tmp_path: Path) -> None:
    repo = tmp_path / "gitrepo"
    repo.mkdir()
    (repo / "file.txt").write_text("hello\n", encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=Test User", "-c", "user.email=test@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "file.txt"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)
    head = read_git_head(repo)
    assert head is not None and len(head) == 40
    assert read_git_head(tmp_path / "not-a-repo") is None
