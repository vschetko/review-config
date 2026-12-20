"""Which GitHub Issues a pull request says it delivers (§9.10)."""
from __future__ import annotations

import re

CLOSING_RE = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d{1,7})\b")
BRANCH_RE = re.compile(r"^(\d{1,7})-")
HTML_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
MAX_TICKETS = 3


def references(body: str | None, branch: str) -> list[int]:
    """Issue numbers in order of appearance: closing keywords in the body, then the branch prefix."""
    text = HTML_COMMENT_RE.sub("", body or "")
    nums: list[int] = []
    for m in CLOSING_RE.finditer(text):
        n = int(m.group(1))
        if n not in nums:
            nums.append(n)
    m = BRANCH_RE.match(branch or "")
    if m and int(m.group(1)) not in nums:
        nums.append(int(m.group(1)))
    return [n for n in nums if n > 0][:MAX_TICKETS]


def strip_html_comments(text: str) -> str:
    return HTML_COMMENT_RE.sub("", text or "")
