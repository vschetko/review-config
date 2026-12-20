"""Parse `git diff` output into per-file changes and the lines GitHub accepts inline comments on.

Inputs are the bytes of two git commands run with the same options (``RAW_ARGS`` and ``PATCH_ARGS``):
``--raw -z`` gives each file's status and paths unambiguously; ``--patch`` gives the hunks.
Git emits both in the same order, so they are paired by position and cross-checked.

Hunks are consumed by the line counts in their ``@@`` headers, never by guessing from line
prefixes, so content such as ``+++ b/x`` or ``diff --git`` inside a hunk cannot confuse the parser.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Options shared by both invocations; append the revision range. `--unified` is patch-only because it
# implies `--patch`, which would mix hunks into the `--raw -z` output.
GIT_DIFF_ARGS = [
    "-c", "core.quotePath=true", "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false",
    "-c", "diff.external=", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
    "--find-renames", "--ignore-submodules=none",
]
RAW_ARGS = [*GIT_DIFF_ARGS, "--raw", "-z"]
PATCH_ARGS = [*GIT_DIFF_ARGS, "--patch", "--unified=3"]

STATUS = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "T": "typechange"}
HUNK_RE = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
SUBMODULE_MODE = "160000"
SYMLINK_MODE = "120000"


class DiffError(Exception):
    """The git output is not what the parser expects. Never guessed around."""


@dataclass
class Hunk:
    new_start: int
    new_count: int
    right_lines: list[int] = field(default_factory=list)  # added or context lines, new-file numbering

    def contains(self, line: int) -> bool:
        return line in self._set

    def __post_init__(self) -> None:
        self._set = set(self.right_lines)

    def _add(self, line: int) -> None:
        self.right_lines.append(line)
        self._set.add(line)


@dataclass
class FileChange:
    path: str               # path in the head tree (old path for deletions)
    old_path: str | None    # set for renames
    status: str             # added | modified | deleted | renamed | typechange
    old_mode: str
    new_mode: str
    binary: bool = False
    additions: int = 0
    deletions: int = 0
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def submodule(self) -> bool:
        return SUBMODULE_MODE in (self.old_mode, self.new_mode)

    @property
    def symlink(self) -> bool:
        return SYMLINK_MODE in (self.old_mode, self.new_mode)

    @property
    def changed_lines(self) -> int:
        return self.additions + self.deletions

    def hunk_for(self, line: int) -> Hunk | None:
        for h in self.hunks:
            if h.contains(line):
                return h
        return None

    def can_anchor(self, line: int, start_line: int | None = None) -> bool:
        """True if GitHub accepts a RIGHT-side comment on `line` (or the range start_line..line)."""
        if self.status == "deleted" or self.binary or self.submodule:
            return False
        h = self.hunk_for(line)
        if h is None:
            return False
        if start_line is None or start_line == line:
            return True
        return start_line < line and h.contains(start_line)


def _decode_path(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DiffError(f"path is not valid UTF-8: {raw!r}") from None


def parse_raw(raw: bytes) -> list[FileChange]:
    """Parse `git diff --raw -z` output."""
    parts = raw.split(b"\0")
    if parts and parts[-1] == b"":
        parts.pop()
    out: list[FileChange] = []
    i = 0
    while i < len(parts):
        meta = parts[i]
        if not meta.startswith(b":"):
            raise DiffError(f"unexpected raw record: {meta[:80]!r}")
        fields = meta[1:].split(b" ")
        if len(fields) != 5:
            raise DiffError(f"unexpected raw record: {meta[:80]!r}")
        old_mode, new_mode, _old_sha, _new_sha, status = (f.decode("ascii") for f in fields)
        letter = status[:1]
        if letter not in STATUS:
            raise DiffError(f"unsupported status {status!r}")
        if letter == "R":
            if i + 2 >= len(parts):
                raise DiffError("truncated rename record")
            old_path, path = _decode_path(parts[i + 1]), _decode_path(parts[i + 2])
            i += 3
        else:
            if i + 1 >= len(parts):
                raise DiffError("truncated raw record")
            path, old_path = _decode_path(parts[i + 1]), None
            i += 2
        out.append(FileChange(path=path, old_path=old_path, status=STATUS[letter],
                              old_mode=old_mode, new_mode=new_mode))
    return out


def _split_patch(patch: bytes) -> list[list[bytes]]:
    lines = patch.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    chunks: list[list[bytes]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith(b"diff --git "):
            raise DiffError(f"expected a diff header, got {line[:80]!r}")
        chunk = [line]
        i += 1
        # extended headers until the first hunk or the next file
        while i < len(lines) and not lines[i].startswith((b"@@ ", b"diff --git ")):
            chunk.append(lines[i])
            i += 1
        # hunks, consumed by their declared counts
        while i < len(lines) and lines[i].startswith(b"@@ "):
            m = HUNK_RE.match(lines[i])
            if not m:
                raise DiffError(f"bad hunk header {lines[i][:80]!r}")
            old_left = int(m.group(2)) if m.group(2) is not None else 1
            new_left = int(m.group(4)) if m.group(4) is not None else 1
            chunk.append(lines[i])
            i += 1
            while old_left > 0 or new_left > 0:
                if i >= len(lines):
                    raise DiffError("hunk ends early")
                body = lines[i]
                tag = body[:1]
                if tag == b" ":
                    old_left -= 1
                    new_left -= 1
                elif tag == b"-":
                    old_left -= 1
                elif tag == b"+":
                    new_left -= 1
                elif tag == b"\\":
                    pass
                elif body == b"":  # an empty context line some tools emit without the leading space
                    old_left -= 1
                    new_left -= 1
                else:
                    raise DiffError(f"bad hunk line {body[:80]!r}")
                if old_left < 0 or new_left < 0:
                    raise DiffError("hunk longer than its header says")
                chunk.append(body)
                i += 1
            while i < len(lines) and lines[i].startswith(b"\\"):
                chunk.append(lines[i])
                i += 1
        chunks.append(chunk)
    return chunks


def _apply_chunk(fc: FileChange, chunk: list[bytes]) -> None:
    hunk: Hunk | None = None
    new_line = 0
    for line in chunk[1:]:
        if hunk is None and (line.startswith(b"Binary files ") or line == b"GIT binary patch"):
            fc.binary = True
            continue
        m = HUNK_RE.match(line) if line.startswith(b"@@ ") else None
        if m:
            hunk = Hunk(new_start=int(m.group(3)), new_count=int(m.group(4)) if m.group(4) is not None else 1)
            fc.hunks.append(hunk)
            new_line = hunk.new_start
            continue
        if hunk is None:
            continue  # extended header
        tag = line[:1]
        if tag == b"+":
            hunk._add(new_line)
            new_line += 1
            fc.additions += 1
        elif tag == b"-":
            fc.deletions += 1
        elif tag == b" " or line == b"":
            hunk._add(new_line)
            new_line += 1


def parse(raw: bytes, patch: bytes) -> list[FileChange]:
    """Pair `--raw -z` records with `--patch` chunks and return every changed file."""
    files = parse_raw(raw)
    chunks = _split_patch(patch)
    if len(files) != len(chunks):
        raise DiffError(f"raw lists {len(files)} files but the patch has {len(chunks)}")
    for fc, chunk in zip(files, chunks):
        header = chunk[0]
        if fc.status != "renamed" and fc.path.encode() not in header and b'"' not in header:
            raise DiffError(f"patch order mismatch at {fc.path!r}")
        _apply_chunk(fc, chunk)
    return files
