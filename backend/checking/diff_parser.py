"""Read a unified diff (as printed by `git diff`) into what a check needs.

For each changed file: its new path, and per hunk the unchanged context lines
and the added lines, each with its line number in the NEW version of the
file. Deleted lines are not kept: a check looks only at the new code.

Files that cannot be checked are listed as skipped, with a reason: not a
Python file, a deleted file, no added lines, or an unusual path. A binary
diff, an empty diff, and text that is not a unified diff are refused. The
size limits are the snippet limits, checked before parsing.

The diff is only read; nothing in it is applied or run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from backend.checking.pipeline import CheckError, prepare_text

FileStatus = Literal["modified", "added", "renamed"]

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
# Letters, digits, "_", ".", "-" and "/": enough for source paths, and safe to
# show inside the prompt's path="..." attribute.
_SAFE_PATH = re.compile(r"^[\w.\-/]+$")
# Missing lines tolerated at the very end of the input: editors often drop
# the trailing context lines (" ") of a pasted diff.
_TRAILING_CONTEXT_SLACK = 3


@dataclass(frozen=True)
class DiffLine:
    number: int  # line number in the new file
    text: str
    added: bool  # False: an unchanged context line


@dataclass(frozen=True)
class Hunk:
    lines: list[DiffLine]

    @property
    def start_line(self) -> int:
        return self.lines[0].number

    @property
    def end_line(self) -> int:
        return self.lines[-1].number


@dataclass(frozen=True)
class DiffFile:
    """A Python file of the diff with at least one added line."""

    path: str  # path in the new version
    old_path: str | None  # the path before a rename, else None
    status: FileStatus
    hunks: list[Hunk]

    @property
    def lines(self) -> list[DiffLine]:
        return [line for hunk in self.hunks for line in hunk.lines]

    @property
    def added_count(self) -> int:
        return sum(line.added for line in self.lines)


@dataclass(frozen=True)
class SkippedFile:
    path: str
    reason: str


@dataclass(frozen=True)
class ParsedDiff:
    files: list[DiffFile]  # the files a check looks at
    skipped: list[SkippedFile]


@dataclass
class _Section:
    """One file of the diff while it is being read."""

    header_path: str | None = None  # from "diff --git a/X b/Y"
    old_path: str | None = None
    new_path: str | None = None
    has_paths: bool = False  # the ---/+++ pair was read
    added_file: bool = False
    deleted_file: bool = False
    rename_from: str | None = None
    rename_to: str | None = None
    unusual_path: bool = False
    binary: bool = False
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def path(self) -> str | None:
        return self.new_path or self.rename_to or self.header_path or self.old_path


def _not_a_diff(why: str) -> CheckError:
    return CheckError(f"The text is not a unified diff: {why}.", "input")


def _git_header_path(rest: str) -> str | None:
    """The path in "diff --git a/P b/P" when both sides are the same."""
    if rest.startswith("a/") and len(rest) % 2 == 1:
        half = len(rest) // 2
        old, new = rest[:half], rest[half + 1 :]
        if new.startswith("b/") and old[2:] == new[2:]:
            return new[2:]
    match = re.match(r"^a/(\S+) b/(\S+)$", rest)
    return match.group(2) if match else None


def _side_path(raw: str, prefix: str, section: _Section) -> str | None:
    """The path of a ---/+++ line, without its a/ or b/ prefix; None for /dev/null."""
    raw = raw.split("\t", 1)[0]  # plain `diff -u` adds a tab and a timestamp
    if raw == "/dev/null":
        return None
    if raw.startswith('"'):  # git quotes paths with unusual characters
        section.unusual_path = True
        return raw.strip('"')
    return raw.removeprefix(prefix)


def _read_hunk(lines: list[str], i: int, section: _Section) -> int:
    """Read the hunk whose @@ header is lines[i]; return the index after it."""
    where = section.path or "a file"
    match = _HUNK.match(lines[i])
    if not match:
        if lines[i].startswith("@@@"):
            raise CheckError(
                "The diff is a combined (merge) diff; paste a diff against one parent.", "input"
            )
        raise _not_a_diff(f"the hunk header on line {i + 1} of the diff cannot be read")
    old_left = int(match.group(2) or 1)
    new_left = int(match.group(4) or 1)
    number = int(match.group(3))
    kept: list[DiffLine] = []
    i += 1
    while old_left > 0 or new_left > 0:
        if i == len(lines):
            if old_left == new_left <= _TRAILING_CONTEXT_SLACK:
                break  # only trailing context lines were cut off
            raise CheckError(
                f"The diff ends in the middle of a hunk in {where}; paste the whole diff.", "input"
            )
        line = lines[i]
        mark, text = line[:1], line[1:]
        if mark in (" ", "") and old_left > 0 and new_left > 0:
            # An empty line is a context line whose space an editor removed.
            kept.append(DiffLine(number, text, added=False))
            number += 1
            old_left -= 1
            new_left -= 1
        elif mark == "+" and new_left > 0:
            kept.append(DiffLine(number, text, added=True))
            number += 1
            new_left -= 1
        elif mark == "-" and old_left > 0:
            old_left -= 1
        elif mark != "\\":  # "\ No newline at end of file" is not a line of the file
            raise CheckError(
                f"A hunk in {where} does not match its @@ header (line {i + 1} of the diff).",
                "input",
            )
        i += 1
    while i < len(lines) and lines[i].startswith("\\"):
        i += 1
    if i < len(lines):
        after = lines[i]
        if (after.startswith("+") and not after.startswith("+++ ")) or (
            after.startswith("-") and not after.startswith("--- ") and after != "-- "
        ):
            raise CheckError(
                f"A hunk in {where} has more lines than its @@ header says "
                f"(line {i + 1} of the diff).",
                "input",
            )
    if kept:
        section.hunks.append(Hunk(kept))
    return i


def _sections(lines: list[str]) -> list[_Section]:
    sections: list[_Section] = []
    current: _Section | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            current = _Section(header_path=_git_header_path(line[len("diff --git ") :]))
            sections.append(current)
        elif line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            if current is None or current.has_paths:  # plain `diff -u`: no "diff --git" line
                current = _Section()
                sections.append(current)
            current.old_path = _side_path(line[4:], "a/", current)
            current.new_path = _side_path(lines[i + 1][4:], "b/", current)
            current.has_paths = True
            i += 2
            continue
        elif line.startswith("@@"):
            if current is None or not current.has_paths:
                raise _not_a_diff("a hunk (@@) comes before its file header (--- and +++)")
            i = _read_hunk(lines, i, current)
            continue
        elif current is not None:
            if line.startswith("new file mode"):
                current.added_file = True
            elif line.startswith("deleted file mode"):
                current.deleted_file = True
            elif line.startswith("rename from "):
                current.rename_from = line[len("rename from ") :]
            elif line.startswith("rename to "):
                current.rename_to = line[len("rename to ") :]
            elif line.startswith("Binary files ") or line == "GIT binary patch":
                current.binary = True
        # Anything else (a commit message, "index ..." lines) is not needed.
        i += 1
    return sections


def _status(section: _Section) -> FileStatus:
    if section.added_file or (section.has_paths and section.old_path is None):
        return "added"
    old = section.rename_from or section.old_path
    if section.rename_to or (old and old != section.path):
        return "renamed"
    return "modified"


def parse_diff(data: bytes | str) -> ParsedDiff:
    """The checkable files of a diff and the skipped ones, or CheckError."""
    lines = prepare_text(data, "diff")  # size, encoding and emptiness first
    sections = _sections(lines)
    if not sections:
        raise _not_a_diff("no file header (diff --git, or --- and +++) was found")

    files: list[DiffFile] = []
    skipped: list[SkippedFile] = []
    seen: set[str] = set()
    for section in sections:
        path = section.path or "(unknown file)"
        if section.binary:
            raise CheckError(
                f"The diff changes a binary file ({path}). Paste a text diff without "
                "binary changes.",
                "input",
            )
        if section.deleted_file or (section.has_paths and section.new_path is None):
            skipped.append(SkippedFile(path, "deleted file"))
            continue
        if section.unusual_path or not _SAFE_PATH.match(path) or ".." in path.split("/"):
            skipped.append(SkippedFile(path, "unsupported characters in the file path"))
            continue
        if path in seen:
            raise CheckError(
                f"The diff changes {path} more than once (for example in several commits); "
                "paste the diff of one change.",
                "input",
            )
        seen.add(path)
        if not path.endswith(".py"):
            skipped.append(SkippedFile(path, "not a Python file"))
            continue
        hunks = section.hunks
        if not any(line.added for hunk in hunks for line in hunk.lines):
            skipped.append(SkippedFile(path, "no added lines"))
            continue
        status = _status(section)
        old_path = (section.rename_from or section.old_path) if status == "renamed" else None
        files.append(DiffFile(path, old_path, status, hunks))
    return ParsedDiff(files, skipped)
