"""Path globs with fixed semantics, matched against the full repository path (no leading slash).

- `*` matches within one path segment, `?` one character in a segment.
- `**` as a whole segment matches zero or more segments (`a/**/b`, `**/x`, `dir/**`).
- `{a,b}` alternatives (no nesting); `[...]` is not supported, so brackets are literal.
Anything malformed raises `GlobError` instead of guessing.
"""
from __future__ import annotations

import re
from functools import lru_cache


class GlobError(ValueError):
    pass


def _segment(seg: str) -> str:
    out, i = [], 0
    while i < len(seg):
        c = seg[i]
        if c == "*":
            if seg[i:i + 2] == "**":
                raise GlobError("'**' must be a whole path segment")
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "{":
            end = seg.find("}", i)
            if end < 0 or "{" in seg[i + 1:end]:
                raise GlobError("unbalanced or nested '{'")
            alts = seg[i + 1:end].split(",")
            if len(alts) < 2 or any(a == "" or any(ch in a for ch in "*?/") for a in alts):
                raise GlobError("'{a,b}' needs plain, non-empty alternatives")
            out.append("(?:" + "|".join(re.escape(a) for a in alts) + ")")
            i = end
        elif c == "}":
            raise GlobError("unbalanced '}'")
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


class Glob:
    """A compiled glob. `**` is handled by dynamic programming over path segments, so no input can
    make matching slow (a regex with nested repetition backtracks exponentially)."""

    def __init__(self, pattern: str):
        if not pattern or pattern.startswith("/") or pattern.endswith("/") or "\\" in pattern or len(pattern) > 300:
            raise GlobError(f"invalid glob {pattern!r}")
        segs = pattern.split("/")
        if any(s == "" for s in segs):
            raise GlobError(f"invalid glob {pattern!r}")
        collapsed: list[str] = []
        for seg in segs:
            if not (seg == "**" and collapsed and collapsed[-1] == "**"):
                collapsed.append(seg)
        self.segments = [None if seg == "**" else re.compile(_segment(seg) + r"\Z") for seg in collapsed]

    def match(self, path: str) -> bool:
        parts = path.split("/")
        segs = self.segments

        @lru_cache(maxsize=None)
        def m(i: int, j: int) -> bool:
            if i == len(segs):
                return j == len(parts)
            if segs[i] is None:   # '**': zero segments, or one more and stay on '**'
                return m(i + 1, j) or (j < len(parts) and m(i, j + 1))
            return j < len(parts) and segs[i].match(parts[j]) is not None and m(i + 1, j + 1)

        return m(0, 0)


@lru_cache(maxsize=1024)
def compile_glob(pattern: str) -> Glob:
    return Glob(pattern)


def match(pattern: str, path: str) -> bool:
    return compile_glob(pattern).match(path)


def match_any(patterns, path: str) -> bool:
    return any(match(p, path) for p in patterns)


def validate(patterns) -> list[str]:
    """Error messages for every invalid pattern."""
    errors = []
    for p in patterns:
        try:
            compile_glob(p)
        except GlobError as e:
            errors.append(str(e))
    return errors
