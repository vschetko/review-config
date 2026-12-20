"""Choose the Docs a Review checks the change against, within a fixed budget (§9.9, A23).

The head version of a Doc is the spec (A10). Docs the PR changes are always included, with their
base version, so the "Doc changes in this PR" section can show what moved.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from crv.globs import match_any

DOC_EXTS = {".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc"}
BUDGET = 240_000
AGENT_FILES = ("CLAUDE.md", "AGENTS.md")
PR_TEMPLATES = (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md", "pull_request_template.md",
                "docs/pull_request_template.md")
INACTIVE_RE = re.compile(r"(?im)^(?:status\s*:\s*|\*\*status\*\*\s*:?\s*|-\s*status\s*:\s*)[\"']?(superseded|deprecated)\b")
STATUS_HEADING_RE = re.compile(r"(?im)^#{1,6}\s*status\s*$\s*^\s*[\"'*_]*(superseded|deprecated)\b")
GLOSSARY_TERM_RE = re.compile(r"(?m)^\*\*([^*\n]{2,60})\*\*\s*:?")


def _is_doc_file(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in DOC_EXTS


def is_candidate(path: str, changed: list[str], include: list[str]) -> bool:
    p = PurePosixPath(path)
    name = p.name
    root = len(p.parts) == 1
    if match_any(include, path):
        return True
    if root and (name.upper().startswith("README") or name.upper().startswith("CHANGELOG")):
        return True
    if not _is_doc_file(path):
        return False
    if p.parts[0] in ("docs", "doc") or name == "GLOSSARY.md" or path in PR_TEMPLATES:
        return True
    if path.startswith(".github/PULL_REQUEST_TEMPLATE/"):
        return True
    return name in AGENT_FILES   # non-root ones are filtered to the nearest per changed file by select()


def is_inactive_adr(path: str, text: str) -> bool:
    if "adr" not in path.lower():
        return False
    head = text[:3000]
    return bool(INACTIVE_RE.search(head) or STATUS_HEADING_RE.search(head))


def glossary_terms(texts: list[str]) -> list[str]:
    terms = set()
    for t in texts:
        terms |= {m.strip() for m in GLOSSARY_TERM_RE.findall(t)}
    return sorted(terms)


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(PurePosixPath(a).parent.parts, PurePosixPath(b).parent.parts):
        if x != y:
            break
        n += 1
    return n


def _count(tokens: list[str], text: str) -> int:
    low = text.lower()
    return sum(len(re.findall(r"(?<![\w])" + re.escape(t.lower()) + r"(?![\w])", low)) for t in tokens)


def nearest_agent_files(changed: list[str], all_paths: set[str]) -> set[str]:
    """For each changed file, the closest CLAUDE.md / AGENTS.md in an ancestor directory."""
    out = set()
    for c in changed:
        for name in AGENT_FILES:
            parent = PurePosixPath(c).parent
            while True:
                candidate = str(parent / name) if str(parent) != "." else name
                if candidate in all_paths:
                    out.add(candidate)
                    break
                if str(parent) == ".":
                    break
                parent = parent.parent
    return out


def select(head_paths: list[str], read_head, read_base, changed_files: list[dict], linked_text: str,
           include: list[str], budget: int = BUDGET) -> dict:
    """Pick Docs. `read_head`/`read_base(path)` return text or None. `linked_text` is the PR body plus
    Ticket text, used to rank Docs they mention first."""
    changed = [f["path"] for f in changed_files]
    all_paths = set(head_paths)
    agent = nearest_agent_files(changed, all_paths)
    pool = []
    for path in sorted(all_paths):
        name = PurePosixPath(path).name
        if name in AGENT_FILES and len(PurePosixPath(path).parts) > 1 and path not in agent:
            continue
        if is_candidate(path, changed, include):
            pool.append(path)
    texts = {}
    for path in pool:
        text = read_head(path)
        if text is not None and not is_inactive_adr(path, text):
            texts[path] = text
    changed_docs = [f for f in changed_files if f["path"] in texts or (f["status"] == "deleted" and is_candidate(
        f["path"], changed, include))]
    stems = sorted({PurePosixPath(c).stem for c in changed if len(PurePosixPath(c).stem) >= 4})
    terms = glossary_terms([t for p, t in texts.items() if PurePosixPath(p).name == "GLOSSARY.md"])
    changed_text = " ".join((read_head(c) or "")[:50_000] for c in changed if c not in texts)
    used_terms = [t for t in terms if _count([t], changed_text)]

    def rank(path: str):
        linked = path in linked_text or (len(PurePosixPath(path).name) > 6 and PurePosixPath(path).name in linked_text)
        prefix = max((_common_prefix(path, c) for c in changed), default=0)
        mentions = _count(stems + used_terms, texts[path][:100_000])
        return (0 if linked else 1, -prefix, -mentions, path)

    included, skipped, used = [], [], 0
    changed_paths = {f["path"] for f in changed_docs}
    for path in sorted(changed_paths & set(texts)):
        included.append(path)
        used += len(texts[path]) + len(read_base(path) or "")
    for path in sorted((p for p in texts if p not in changed_paths), key=rank):
        size = len(texts[path])
        if used + size <= budget:
            included.append(path)
            used += size
        else:
            skipped.append(path)
    return {"shortlist": included, "skipped": skipped,
            "changed": [{"path": f["path"], "additions": f["additions"], "deletions": f["deletions"]} for f in changed_docs],
            "texts": {p: texts[p] for p in included},
            "base_texts": {p: t for p in changed_paths if (t := read_base(p)) is not None}}
