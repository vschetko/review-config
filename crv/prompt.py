"""Compose the prompts for `assess` and `confirm`, and the confirm job's input (PLAN §10).

A prompt holds only trusted text: the files in `prompts/`, the Maintainers' Repository aspect
instructions from the default branch, and values that were validated in the manifest (ids, numbers,
enum values). Nothing written in the pull request is pasted into a prompt, not even a file path:
the model reads that material from `/w/context` as data (I4, A1).
"""
from __future__ import annotations

from pathlib import Path

from crv.aspects import ASPECTS
from crv.review import _check_candidate
from crv.sanitize import strip_invisible

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
ASPECT_FILES = {"correctness": "core", "tests": "core", "performance": "core", "style": "core",
                "security": "security", "docs-compliance": "docs-compliance", "database-impact": "database-impact",
                "api-compatibility": "api-compatibility", "operations": "operations"}
INSTRUCTIONS_LIMIT = 20_000
WINDOW = 20


def _read(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8").strip()


def _aspect_sections(manifest: dict, aspects: list[str], read_instructions) -> list[str]:
    names = {a["id"]: a["name"] for a in manifest["aspects"]}
    out, seen = [], set()
    for a in aspects:
        if a in ASPECT_FILES:
            f = ASPECT_FILES[a]
            if f not in seen:
                seen.add(f)
                out.append(_read(f"aspects/{f}.md"))
        elif a.startswith("repo-"):
            text = strip_invisible(read_instructions(a[len("repo-"):]) or "")[:INSTRUCTIONS_LIMIT]
            text = text.replace("</repository-instructions>", "")
            out.append(_read("aspects/repository-aspect.md").replace("{name}", strip_invisible(names[a])[:100])
                       .replace("{id}", a).replace("{instructions}", text.strip() or "(empty)"))
        else:
            raise ValueError(f"no prompt for Aspect {a!r}")
    return out


def _languages(manifest: dict, language: str | None) -> list[str]:
    langs = sorted({f["language"] for f in manifest["files"] if f["reviewable"]} if language is None else {language})
    return [_read(f"languages/{lang}.md") for lang in langs if (PROMPTS / "languages" / f"{lang}.md").exists()]


def _run_facts(manifest: dict, aspects: list[str]) -> list[str]:
    names = {a["id"]: a["name"] for a in manifest["aspects"]}
    lines = ["# This run", "",
             f"- Round {manifest['round']}; scope `{manifest['scope']['kind']}`.",
             "- Aspects: " + ", ".join(f"{names[a]} (`{a}`)" for a in aspects) + ".",
             "- Each Candidate's `aspect` must be one of: " + ", ".join(f"`{a}`" for a in aspects) + "."]
    if "docs-compliance" not in aspects:
        lines.append("- Docs compliance is not part of this run: return `docs_compliance` as an empty list.")
    if manifest["settings"]["min_severity"] == "major":
        lines.append("- This pull request is large: report only blocker and major problems.")
    return lines


def assess(manifest: dict, group_id: str, read_instructions) -> str:
    """The prompt for one Aspect group. `read_instructions(id)` returns a Repository aspect's text."""
    group = next(g for g in manifest["groups"] if g["id"] == group_id)
    parts = [_read("common.md"), _read("severity.md")]
    if manifest["profile"]["name"] == "lean" and len(group["aspects"]) > 1:
        parts.append(_read("lean.md"))
    parts.append("# Aspects\n\n" + "\n\n".join(_aspect_sections(manifest, group["aspects"], read_instructions)))
    if group["language"]:
        parts.append(f"# Files in this group\n\nReview only the changed files whose `language` is `{group['language']}`; "
                     "other files are reviewed by another group.")
    parts += _languages(manifest, group["language"])
    parts.append("\n".join(_run_facts(manifest, group["aspects"])))
    return "\n\n".join(parts) + "\n"


def confirm(manifest: dict) -> str:
    parts = [_read("common.md"), _read("severity.md"), _read("confirm.md"),
             f"# This run\n\n- Round {manifest['round']}; scope `{manifest['scope']['kind']}`."]
    return "\n\n".join(parts) + "\n"


def _window(text: str | None, line: int, start: int | None) -> str:
    if text is None:
        return ""
    lines = text.split("\n")
    lo, hi = max(1, (start or line) - WINDOW), min(len(lines), line + WINDOW)
    width = len(str(hi))
    return "\n".join(f"{n:>{width}}| {lines[n - 1]}" for n in range(lo, hi + 1))


def confirm_input(manifest: dict, results: dict[str, dict], read_head) -> dict:
    """What the confirm job reads: the Candidates `build()` will accept, numbered exactly as `build()`
    numbers them (`<group>:<n>`, counting every Candidate in the group's output), with the code around
    each; the groups that failed; and the previous Round's open Findings."""
    files = {f["path"]: f for f in manifest["files"]}
    candidates, failed = [], []
    for g in manifest["groups"]:
        res = results.get(g["id"])
        if not res or res.get("status") != "ok":
            failed.append(g["id"])
            continue
        for n, c in enumerate(res["output"]["candidates"], 1):
            if _check_candidate(c, g["aspects"], files):
                continue
            candidates.append({"id": f"{g['id']}:{n}", **c,
                               "code": strip_invisible(_window(read_head(c["path"]), c["line"], c["start_line"]))})
    previous = [{k: p[k] for k in ("id", "aspect", "severity", "title", "path", "line", "excerpt")}
                for p in (manifest["previous"] or {}).get("findings", []) if p["status"] == "open"]
    return {"candidates": candidates, "failed_groups": failed, "previous_open": previous}


def check_coverage() -> list[str]:
    """Built-in Aspects without a prompt section (must be empty)."""
    return [a for a in ASPECTS if a not in ASPECT_FILES or not (PROMPTS / "aspects" / f"{ASPECT_FILES[a]}.md").exists()]
