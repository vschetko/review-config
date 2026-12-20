"""Deterministic Findings computed by gather, with no model involved (I15, §9.5)."""
from __future__ import annotations

from crv.globs import match_any
from crv.sanitize import find_bidi


def bidi(files: list[dict], read_head) -> list[dict]:
    """A Security Finding for every changed line holding bidirectional control characters (Trojan Source)."""
    out = []
    for f in files:
        if not f["reviewable"]:
            continue
        text = read_head(f["path"])
        if text is None:
            continue
        in_hunks = {n for start, count in f["hunks"] for n in range(start, start + count)}
        for line, codepoints in find_bidi(text):
            if line not in in_hunks:
                continue
            out.append({"key": f"bidi:{f['path']}:{line}", "aspect": "security", "kind": "defect", "severity": "major",
                        "title": "Bidirectional control characters in code",
                        "description": f"Line {line} contains {', '.join(codepoints)}. Code with bidirectional controls can "
                                       "display differently from how it runs (Trojan Source, CVE-2021-42574). Remove them, "
                                       "or use escape sequences if they are intended in a string.",
                        "path": f["path"], "line": line, "evidence": f"{', '.join(codepoints)} on line {line}"})
    return out


def regeneration(rules: list[dict], files: list[dict]) -> list[dict]:
    """A minor Finding for each `generated` rule whose source changed while its output didn't."""
    changed = {f["path"] for f in files}
    out = []
    for r in rules:
        sources = sorted(p for p in changed if match_any([r["source"]], p))
        if sources and r["output"] not in changed:
            out.append({"key": f"regen:{r['output']}", "aspect": "correctness", "kind": "defect", "severity": "minor",
                        "title": "Generated file not regenerated",
                        "description": f"`{r['output']}` is generated from `{r['source']}`, which this pull request changes "
                                       f"({len(sources)} file(s), e.g. `{sources[0]}`), but the generated file is unchanged. "
                                       "Regenerate it and commit the result.",
                        "path": r["output"], "line": 1, "evidence": sources[0]})
    return out
