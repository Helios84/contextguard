"""Keep the part of a pull request's diff that a check covers.

A file is in scope when it is a Python file inside one of the repository's
"include" folders and matches none of its "exclude" patterns (the same scope
as the index; see config.json). Deleted files are left out (a check looks only
at new code). The in-scope part is then checked like a pasted diff, under the
same size limits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.checking.pipeline import MAX_SNIPPET_BYTES, MAX_SNIPPET_LINES
from backend.config import RepoConfig
from backend.indexing.files import SOURCE_SUFFIX, glob_to_regex, is_secret_file, matches_any

_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$")


@dataclass(frozen=True)
class FileChange:
    path: str
    status: str  # "modified", "added", "renamed" or "deleted"
    added_lines: int
    removed_lines: int
    text: str  # this file's part of the diff


@dataclass(frozen=True)
class OutOfScope:
    path: str
    reason: str


@dataclass
class ScopedDiff:
    files: list[FileChange] = field(default_factory=list)
    skipped: list[OutOfScope] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(f.text for f in self.files)

    @property
    def lines(self) -> int:
        return self.text.count("\n")

    @property
    def size_bytes(self) -> int:
        return len(self.text.encode("utf-8"))

    @property
    def added_lines(self) -> int:
        return sum(f.added_lines for f in self.files)

    @property
    def empty(self) -> bool:
        return not any(f.added_lines for f in self.files)

    @property
    def too_large(self) -> bool:
        return self.size_bytes > MAX_SNIPPET_BYTES or self.lines > MAX_SNIPPET_LINES

    def sizes(self) -> dict[str, int]:
        return {
            "files": len(self.files),
            "lines": self.lines,
            "bytes": self.size_bytes,
            "added_lines": self.added_lines,
            "limit_lines": MAX_SNIPPET_LINES,
            "limit_bytes": MAX_SNIPPET_BYTES,
        }


def _sections(diff: str) -> list[str]:
    """The diff cut at every "diff --git" line, each part with its line endings."""
    parts: list[str] = []
    for line in diff.replace("\r\n", "\n").splitlines(keepends=True):
        if line.startswith("diff --git ") or not parts:
            parts.append(line)
        else:
            parts[-1] += line
    return [p for p in parts if p.startswith("diff --git ")]


def _change(section: str) -> FileChange | None:
    lines = section.splitlines()
    header = _HEADER.match(lines[0])
    if header is None:
        return None
    path = header.group(2)
    status = "modified"
    added = removed = 0
    in_hunk = False
    for line in lines[1:]:
        if line.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            if line.startswith("new file mode"):
                status = "added"
            elif line.startswith("deleted file mode") or line == "+++ /dev/null":
                status = "deleted"
            elif line.startswith("rename to "):
                status = "renamed"
            elif line.startswith("+++ b/"):
                path = line[len("+++ b/"):]
        elif line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return FileChange(path, status, added, removed, section)


def _reason(change: FileChange, config: RepoConfig, excluded: list[re.Pattern[str]]) -> str | None:
    """Why a file is not checked, or None when it is in scope."""
    path = change.path
    if change.status == "deleted":
        return "deleted file"
    if "\nBinary files " in change.text or "\nGIT binary patch" in change.text:
        return "binary file"
    if not path.endswith(SOURCE_SUFFIX):
        return "not a Python file"
    if is_secret_file(path.rsplit("/", 1)[-1]):
        return "not checked (credential file name)"
    folders = [p if p.endswith("/") else p + "/" for p in config.include]
    if not any(path.startswith(folder) for folder in folders):
        return f"outside {', '.join(config.include)}"
    if matches_any(path, excluded):
        return "excluded by the repository config (tests, migrations or generated code)"
    return None


def scope_diff(diff: str, config: RepoConfig) -> ScopedDiff:
    """Split a pull request diff into the files a check covers and the rest."""
    excluded = [glob_to_regex(p) for p in config.exclude]
    scoped = ScopedDiff()
    for section in _sections(diff):
        change = _change(section)
        if change is None:  # e.g. a path with spaces: the header cannot be split safely
            header = section.splitlines()[0].removeprefix("diff --git ")
            scoped.skipped.append(OutOfScope(header[:200], "unusual file path"))
            continue
        reason = _reason(change, config, excluded)
        if reason is None:
            scoped.files.append(change)
        else:
            scoped.skipped.append(OutOfScope(change.path, reason))
    return scoped
