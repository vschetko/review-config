"""Make untrusted text safe to post as GitHub markdown (I8) and to show the model (I15).

Every function returns markdown in which untrusted text can't:
- render HTML, images or links, except bare links into this repository;
- mention people or teams, or reference other repositories (which notifies them);
- forge an HTML-comment marker, even inside code;
- open a code fence that swallows the rest of the review.

Model text is handled one line at a time. Inline code spans of one or two backticks that close on
the same line are kept; every other backtick is escaped. Outside code spans, markdown syntax that can
create structure is escaped.
"""
from __future__ import annotations

import re
import unicodedata

BIDI = {0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)}
KEEP_CONTROLS = {"\n", "\t"}

URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>`]*")
MENTION_RE = re.compile(r"(?<![A-Za-z0-9_`])@(?=[A-Za-z0-9])[A-Za-z0-9-]+(?:/[A-Za-z0-9._-]+)?")
XREF_RE = re.compile(r"(?<![A-Za-z0-9_`/])[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+(?:#\d+|@[0-9a-fA-F]{7,64})\b")
BACKTICKS_RE = re.compile(r"`+")
ESCAPES = str.maketrans({"\\": "\\\\", "&": "&amp;", "<": "&lt;", ">": "&gt;", "[": "\\[", "]": "\\]"})


def strip_invisible(text: str) -> str:
    """Remove format characters (zero-width, bidi, tag characters, BOM), controls except newline and
    tab, and line/paragraph separators. Carriage returns become newlines."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in KEEP_CONTROLS or cat not in ("Cf", "Cc", "Zl", "Zp", "Cs", "Co", "Cn") or ch == " ":
            out.append(ch)
    return "".join(out)


def find_bidi(text: str) -> list[tuple[int, list[str]]]:
    """Lines (1-based) holding bidirectional control characters, with their code point names."""
    hits = []
    for n, line in enumerate(text.split("\n"), 1):   # git numbers lines by "\n" only
        found = sorted({f"U+{ord(c):04X}" for c in line if ord(c) in BIDI})
        if found:
            hits.append((n, found))
    return hits


def neutralize_markers(text: str) -> str:
    """No untrusted text may contain an HTML comment opener or closer, even inside code (I10)."""
    return text.replace("<!--", "<!\u2011\u2011").replace("-->", "\u2011\u2011>")


def code(text: str) -> str:
    """An inline code span holding `text` literally (single line), with markers neutralised."""
    text = neutralize_markers(strip_invisible(text)).replace("\n", " ")
    if not text:
        return ""
    run = max((len(m) for m in BACKTICKS_RE.findall(text)), default=0)
    fence = "`" * (run + 1)
    pad = " " if text.startswith("`") or text.endswith("`") or (text.startswith(" ") and text.endswith(" ")) else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def code_block(text: str, lang: str = "") -> str:
    """A fenced block holding `text` literally. The fence is longer than any backtick run inside."""
    text = neutralize_markers(strip_invisible(text)).rstrip("\n")
    run = max((len(m) for m in BACKTICKS_RE.findall(text)), default=0)
    fence = "`" * max(3, run + 1)
    lang = lang if re.fullmatch(r"[a-z0-9+-]{0,20}", lang) else ""
    return f"{fence}{lang}\n{text}\n{fence}"


def _repo_link_re(repo: str) -> re.Pattern:
    return re.compile(r"(?i)^https://github\.com/" + re.escape(repo) + r"(?:[/?#][^\s<>`\[\]()]*)?$")


def _plain(text: str, repo_link: re.Pattern) -> str:
    """Escape a segment that is outside any code span."""
    out = []
    pos = 0
    tokens = []
    for rx, kind in ((URL_RE, "url"), (MENTION_RE, "mention"), (XREF_RE, "xref")):
        tokens += [(m.start(), m.end(), kind) for m in rx.finditer(text)]
    tokens.sort()
    for start, end, kind in tokens:
        if start < pos:
            continue  # overlaps an earlier token
        out.append(text[pos:start].translate(ESCAPES))
        token = text[start:end]
        if kind == "url":
            stripped = token.rstrip(".,;:!?)'\"")
            trail = token[len(stripped):]
            safe = repo_link.match(stripped) and not re.search(r"(?i)\.\.|%2e|%5c|\\", stripped)
            out.append((stripped if safe else code(stripped)) + trail.translate(ESCAPES))
        else:
            out.append(code(token))
        pos = end
    out.append(text[pos:].translate(ESCAPES))
    return "".join(out)


def _line(line: str, repo_link: re.Pattern) -> str:
    out = []
    pos = 0
    runs = list(BACKTICKS_RE.finditer(line))
    i = 0
    while i < len(runs):
        opener = runs[i]
        n = len(opener.group())
        closer = None
        if n <= 2:
            for j in range(i + 1, len(runs)):
                if len(runs[j].group()) == n:
                    closer = j
                    break
        if closer is None:
            out.append(_plain(line[pos:opener.start()], repo_link) + "\\`" * n)
            pos = opener.end()
            i += 1
            continue
        out.append(_plain(line[pos:opener.start()], repo_link))
        content = line[opener.end():runs[closer].start()]
        out.append(code(content) if content.strip() else "\\`" * n * 2)
        pos = runs[closer].end()
        i = closer + 1
    out.append(_plain(line[pos:], repo_link))
    return "".join(out)


def inline(text: str, repo: str, *, multiline: bool = True, limit: int | None = None) -> str:
    """Model-written prose → safe markdown. `repo` is `owner/name`; links into it stay clickable."""
    text = neutralize_markers(strip_invisible(text))
    if limit is not None and len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    repo_link = _repo_link_re(repo)
    lines = [_line(line, repo_link) for line in text.split("\n")]
    if not multiline:
        return " ".join(line.strip() for line in lines if line.strip())
    return "\n".join(lines).strip("\n")


def cell(text: str, repo: str, limit: int | None = None) -> str:
    """Safe markdown for one table cell: a single line, with pipes escaped (also inside code)."""
    return inline(text, repo, multiline=False, limit=limit).replace("|", "\\|")
