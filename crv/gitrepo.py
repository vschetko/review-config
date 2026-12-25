"""Read-only access to the target repository through git objects (A22).

Every file is read as a blob (`git cat-file`), never through the filesystem, so a symlink in the PR is
just its target text and can't point a reader at `/proc` or the runner's files. Every git call runs
with hooks disabled, no system or global config, no LFS smudge and no prompts, and with arguments
passed as a list (I4).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from crv.diff import PATCH_ARGS, RAW_ARGS, FileChange, parse

# A full commit ID: 40 hex digits, or 64 in a repository that uses SHA-256 (`git init --object-format=sha256`).
SHA_PATTERN = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
SHA_RE = re.compile(SHA_PATTERN)
SAFE_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_LFS_SKIP_SMUDGE": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
BASE_ARGS = ["-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", "-c", "protocol.file.allow=never"]
REGULAR_MODES = {"100644", "100755"}


class GitError(Exception):
    pass


def is_sha(value) -> bool:
    return isinstance(value, str) and SHA_RE.fullmatch(value) is not None


def check_sha(sha: str) -> str:
    if not is_sha(sha):
        raise GitError(f"not a full commit SHA: {sha!r}")
    return sha


def safe_relpath(path: str) -> bool:
    parts = path.split("/")
    return bool(path) and not path.startswith("/") and "" not in parts and ".." not in parts and "." not in parts \
        and ".git" not in parts and "\0" not in path


class Git:
    def __init__(self, repo_dir: str | Path, timeout: int = 300):
        self.dir = str(repo_dir)
        self.timeout = timeout
        self.env = {**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME")}, **SAFE_ENV}

    def run(self, *args: str, input: bytes | None = None, check: bool = True) -> bytes:
        proc = subprocess.run(["git", *BASE_ARGS, *args], cwd=self.dir, env=self.env, input=input,
                              capture_output=True, timeout=self.timeout)
        if check and proc.returncode != 0:
            raise GitError(f"git {args[0]} failed ({proc.returncode}): {proc.stderr.decode(errors='replace')[:300]}")
        return proc.stdout

    def has_commit(self, sha: str) -> bool:
        proc = subprocess.run(["git", *BASE_ARGS, "cat-file", "-e", f"{check_sha(sha)}^{{commit}}"], cwd=self.dir,
                              env=self.env, capture_output=True, timeout=self.timeout)
        return proc.returncode == 0

    def merge_base(self, a: str, b: str) -> str:
        return check_sha(self.run("merge-base", check_sha(a), check_sha(b)).decode().strip())

    def diff(self, a: str, b: str) -> tuple[list[FileChange], bytes]:
        raw = self.run(*RAW_ARGS, check_sha(a), check_sha(b))
        patch = self.run(*PATCH_ARGS, a, b)
        return parse(raw, patch), patch

    def is_ancestor(self, a: str, b: str) -> bool:
        proc = subprocess.run(["git", *BASE_ARGS, "merge-base", "--is-ancestor", check_sha(a), check_sha(b)],
                              cwd=self.dir, env=self.env, capture_output=True, timeout=self.timeout)
        return proc.returncode == 0

    def changed_paths(self, a: str, b: str) -> set[str]:
        out = self.run("diff", "--no-ext-diff", "--name-only", "-z", "--no-renames", check_sha(a), check_sha(b))
        return {p.decode("utf-8", "replace") for p in out.split(b"\0") if p}

    def tree(self, sha: str) -> "Tree":
        return Tree(self, check_sha(sha))

    def worktree(self, path: str | Path, sha: str) -> None:
        self.run("worktree", "add", "--detach", "--force", str(path), check_sha(sha))

    def attr(self, name: str, source_sha: str, paths: list[str]) -> set[str]:
        """Paths whose attribute `name` is set, reading .gitattributes from `source_sha` (not the PR)."""
        if not paths:
            return set()
        out = self.run("check-attr", f"--source={check_sha(source_sha)}", "-z", "--stdin", name,
                       input=b"\0".join(p.encode() for p in paths) + b"\0")
        fields = out.split(b"\0")
        result = set()
        for i in range(0, len(fields) - 2, 3):
            path, _attr, value = fields[i], fields[i + 1], fields[i + 2]
            if value in (b"set", b"true"):
                result.add(path.decode("utf-8", "replace"))
        return result


class Tree:
    """Files of one commit, read as git blobs. Symlinks and submodules are never read."""

    def __init__(self, git: Git, sha: str):
        self.git, self.sha = git, sha
        self._entries: dict[str, tuple[str, int]] | None = None

    def entries(self) -> dict[str, tuple[str, int]]:
        if self._entries is None:
            out = self.git.run("ls-tree", "-r", "-z", "--long", "--full-tree", self.sha)
            entries = {}
            for rec in out.split(b"\0"):
                if not rec:
                    continue
                meta, path = rec.split(b"\t", 1)
                mode, kind, _obj, size = meta.split()
                if kind == b"blob" and mode.decode() in REGULAR_MODES:
                    entries[path.decode("utf-8", "replace")] = (mode.decode(), int(size))
            self._entries = entries
        return self._entries

    def paths(self) -> list[str]:
        return sorted(self.entries())

    def exists(self, path: str) -> bool:
        return path in self.entries()

    def read(self, path: str, max_bytes: int = 2_000_000) -> bytes | None:
        entry = self.entries().get(path)
        if entry is None or entry[1] > max_bytes or not safe_relpath(path):
            return None
        return self.git.run("cat-file", "blob", f"{self.sha}:{path}")

    def text(self, path: str, max_bytes: int = 2_000_000) -> str | None:
        data = self.read(path, max_bytes)
        return None if data is None else data.decode("utf-8", "replace")
