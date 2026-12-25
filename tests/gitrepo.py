"""Test helper: build throwaway git repositories and diff them with the production options."""
import os
import subprocess
import tempfile
from pathlib import Path

from crv.diff import PATCH_ARGS, RAW_ARGS, parse

ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


class Repo:
    def __init__(self, object_format: str = "sha1"):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main", f"--object-format={object_format}")

    def close(self):
        self._tmp.cleanup()

    def git(self, *args: str, binary: bool = False):
        out = subprocess.run(["git", *args], cwd=self.root, env=ENV, check=True, capture_output=True).stdout
        return out if binary else out.decode()

    def write(self, path: str, content, mode: int | None = None):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
        if mode:
            p.chmod(mode)

    def commit(self, msg: str = "c") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)
        return self.git("rev-parse", "HEAD").strip()

    def diff(self, a: str, b: str):
        raw = self.git(*RAW_ARGS, a, b, binary=True)
        patch = self.git(*PATCH_ARGS, a, b, binary=True)
        return parse(raw, patch)


def lines(n: int, prefix: str = "line") -> str:
    return "".join(f"{prefix} {i}\n" for i in range(1, n + 1))
