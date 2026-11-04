"""Find the source files to index inside a clone, safely.

Only folders listed in config.json `include` are walked, and only `*.py`
files are returned. On top of the config excludes there are hard guards that
no config can turn off: secret-looking files are never opened, symbolic links
and junctions are never followed, nothing outside the scope is returned, and
dependency or VCS folders are skipped.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__"})
SOURCE_SUFFIX = ".py"


def is_secret_file(name: str) -> bool:
    """True for .env, .env.*, *.pem and *.key files, whatever else they look like."""
    lower = name.lower()
    return lower.startswith(".env") or lower.endswith((".pem", ".key"))


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a glob where `**` spans folders and `*` stays inside one name."""
    out: list[str] = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out))


def matches_any(rel_path: str, patterns: Iterable[re.Pattern[str]]) -> bool:
    return any(p.fullmatch(rel_path) for p in patterns)


def _is_link(path: Path) -> bool:
    isjunction = getattr(os.path, "isjunction", None)  # Python 3.12+
    return path.is_symlink() or bool(isjunction and isjunction(path))


def resolve_scope(root: Path, include: str) -> Path:
    """Folder for one `include` entry; it must be a relative path inside the clone."""
    relative = PurePosixPath(include.replace("\\", "/"))
    if relative.is_absolute() or PureWindowsPath(include).drive or ".." in relative.parts:
        raise ValueError(f"include path {include!r} must be relative to the repository root")
    scope = (root / relative).resolve()
    if not scope.is_relative_to(root):
        raise ValueError(f"include path {include!r} points outside the repository")
    if not scope.is_dir():
        raise ValueError(f"include path {include!r} is not a folder in the clone")
    return scope


@dataclass(frozen=True)
class SourceFile:
    rel_path: str  # POSIX path relative to the repository root
    path: Path


@dataclass
class FileWalk:
    files: list[SourceFile] = field(default_factory=list)
    excluded: Counter[str] = field(default_factory=Counter)  # reason -> count


def walk_sources(root: Path, include: list[str], exclude: list[str]) -> FileWalk:
    """All *.py files in scope, sorted by path, plus counts of what was left out."""
    root = root.resolve()
    patterns = [glob_to_regex(p) for p in exclude]
    walk = FileWalk()
    seen: set[str] = set()

    for entry in include:
        scope = resolve_scope(root, entry)
        for dirpath, dirnames, filenames in os.walk(scope, followlinks=False):
            current = Path(dirpath)
            kept = []
            for name in sorted(dirnames):
                if name in SKIP_DIRS:
                    continue
                if _is_link(current / name):
                    walk.excluded["link"] += 1
                    continue
                kept.append(name)
            dirnames[:] = kept

            for name in sorted(filenames):
                path = current / name
                if is_secret_file(name):
                    walk.excluded["secret"] += 1
                    continue
                if not name.endswith(SOURCE_SUFFIX):
                    continue
                if _is_link(path) or not path.resolve().is_relative_to(scope):
                    walk.excluded["link"] += 1
                    continue
                rel_path = path.relative_to(root).as_posix()
                if matches_any(rel_path, patterns):
                    walk.excluded["config_exclude"] += 1
                    continue
                if rel_path not in seen:
                    seen.add(rel_path)
                    walk.files.append(SourceFile(rel_path, path))

    walk.files.sort(key=lambda f: f.rel_path)
    return walk
