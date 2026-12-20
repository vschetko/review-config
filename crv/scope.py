"""What the model is asked to review this Round (PLAN §9 step 13, §14), and the diff context it gets up front.

Scope kinds:
- `full`: the whole pull request diff (Round 1, a rebase or force-push, or a previous Round that
  didn't assess every Aspect that runs now);
- `incremental`: only what changed since the previous reviewed SHA, which is an ancestor of the head;
- `none`: nothing reviewable changed since the previous Round, so no model runs at all.
"""
from __future__ import annotations

MAX_CONTEXT_CHARS = 400_000


def decide(previous: dict | None, head: str, is_ancestor, running_aspects: list[str]) -> tuple[str, str | None, str | None]:
    """(kind, since SHA, note). `is_ancestor(a, b)` says whether commit a is an ancestor of b."""
    if not previous:
        return "full", None, None
    since = previous["reviewed_sha"]
    missing = [a for a in running_aspects if a not in previous["assessed"]]
    if missing:
        return "full", None, (f"Round {previous['round']} did not assess every Aspect that runs now, "
                              "so the whole pull request is reviewed again.")
    if since == head:
        return "none", since, None
    if not is_ancestor(since, head):
        return "full", None, (f"The previous reviewed commit `{since[:12]}` is not an ancestor of the head "
                              "(rebase or force-push), so the whole pull request is reviewed again.")
    return "incremental", since, None


def diff_context(targets: dict[str, list[list[int]]], read_head, around: int) -> tuple[str, int]:
    """Markdown with each hunk's head lines and `around` lines either side, numbered like the head file.
    `targets`: path -> hunks [[start, count], ...] on the head side. Returns (text, files cut for size)."""
    out: list[str] = []
    size = cut = 0
    for path in sorted(targets):
        text = read_head(path)
        if text is None:
            continue
        lines = text.split("\n")
        ranges: list[list[int]] = []
        for start, count in targets[path]:
            lo, hi = max(1, start - around), min(len(lines), start + max(count, 1) - 1 + around)
            if ranges and lo <= ranges[-1][1] + 1:
                ranges[-1][1] = max(ranges[-1][1], hi)
            else:
                ranges.append([lo, hi])
        if not ranges:
            continue
        width = len(str(ranges[-1][1]))
        block = [f"### `{path}`", ""]
        for lo, hi in ranges:
            block.append("```")
            block += [f"{n:>{width}}| {lines[n - 1]}" for n in range(lo, hi + 1)]
            block += ["```", ""]
        chunk = "\n".join(block)
        if size + len(chunk) > MAX_CONTEXT_CHARS:
            cut += 1
            continue
        out.append(chunk)
        size += len(chunk)
    return "\n".join(out), cut
