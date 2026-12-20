"""Classify changed files, decide which Aspects are triggered, and build the Aspect group matrix."""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Callable

from crv.aspects import ALWAYS, ASPECTS, CORE, TRIGGERED
from crv.diff import FileChange
from crv.files import is_lockfile, language
from crv.globs import match_any

TRIGGERS = json.loads((Path(__file__).resolve().parent.parent / "config" / "triggers.json").read_text(encoding="utf-8"))
GENERATED_HEADER = re.compile(r"(//|#) Code generated .* DO NOT EDIT\.")
MAX_FILE_BYTES = 1_000_000
MAX_GROUPS = 9
Reader = Callable[[str], "bytes | None"]


def classify(changes: list[FileChange], head: Reader, linguist_generated: set[str], repo_cfg: dict) -> list[dict]:
    """Manifest entries for every changed file, with `reviewable` and the reason when it isn't."""
    out = []
    for fc in changes:
        reason = None
        content = None if fc.status == "deleted" else head(fc.path)
        if fc.status == "deleted":
            reason = "deleted"
        elif fc.submodule:
            reason = "submodule"
        elif fc.symlink:
            reason = "symlink"
        elif fc.binary:
            reason = "binary"
        elif is_lockfile(fc.path):
            reason = "lockfile"
        elif fc.path in linguist_generated:
            reason = "linguist-generated"
        elif match_any(repo_cfg.get("skip", []), fc.path):
            reason = "skipped by config"
        elif content is None:
            reason = "unreadable"
        elif len(content) > MAX_FILE_BYTES:
            reason = "over 1 MB"
        elif any(GENERATED_HEADER.search(line) for line in content.decode("utf-8", "replace").splitlines()[:5]):
            reason = "generated header"
        out.append({"path": fc.path, "old_path": fc.old_path, "status": fc.status, "language": language(fc.path),
                    "reviewable": reason is None, "reason": reason, "additions": fc.additions,
                    "deletions": fc.deletions, "hunks": [[h.new_start, h.new_count] for h in fc.hunks]})
    return out


def _go_imports(content: bytes, packages: list[str]) -> bool:
    text = content.decode("utf-8", "replace")
    return any(re.search(r'"' + re.escape(p) + r'(/[^"]*)?"', text) for p in packages)


def _go_public(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return path.endswith(".go") and not path.endswith("_test.go") and not {"internal", "cmd", "testdata"} & set(parts)


def triggered(files: list[dict], head: Reader, repo_cfg: dict) -> dict[str, list[str]]:
    """Triggered aspect id -> the reviewable paths that triggered it."""
    reviewable = [f for f in files if f["reviewable"]]
    hits: dict[str, list[str]] = {}
    for aspect in TRIGGERED:
        rule = TRIGGERS[aspect]
        override = repo_cfg.get("triggers", {}).get(aspect.replace("-", "_"), {})
        globs = override["replace"] if "replace" in override else rule["globs"] + override.get("add", [])
        for f in reviewable:
            p = f["path"]
            hit = match_any(globs, p)
            if not hit and rule.get("go_public_api") and "replace" not in override:
                hit = _go_public(p)
            if not hit and rule.get("go_imports") and p.endswith(".go"):
                content = head(p)
                hit = content is not None and _go_imports(content, rule["go_imports"])
            if hit:
                hits.setdefault(aspect, []).append(p)
    for a in repo_cfg.get("repository_aspects", []):
        paths = [f["path"] for f in reviewable if match_any(a["paths"], f["path"])]
        if paths:
            hits["repo-" + a["id"]] = paths
    return hits


def matrix(files: list[dict], hits: dict[str, list[str]], repo_cfg: dict, prof: dict) -> tuple[list, list, dict, list]:
    """(groups, aspects, settings, notes) for the manifest. The profile decides the grouping (PLAN §3.1):
    `single` puts every Aspect that runs into one group, `all`; `per-group` gives each Aspect group a job."""
    reviewable = [f for f in files if f["reviewable"]]
    lines = sum(f["additions"] + f["deletions"] for f in reviewable)
    notes: list[str] = []
    settings = {"nits": bool(repo_cfg.get("nits", False)), "min_severity": "nit"}
    groups: list[dict] = []
    if not reviewable:
        return [], [{**a, "triggered": False} for a in _aspects(repo_cfg, {}, set())], settings, notes
    if prof["grouping"] == "single":
        ran = {"repo-" + a["id"] for a in repo_cfg.get("repository_aspects", []) if "repo-" + a["id"] in hits}
        aspects = list(ALWAYS) + [a for a in TRIGGERED if a in hits] + \
            ["repo-" + a["id"] for a in repo_cfg.get("repository_aspects", []) if "repo-" + a["id"] in ran]
        return [{"id": "all", "aspects": aspects, "language": None}], _aspects(repo_cfg, hits, ran), settings, notes
    split_lines = prof["limits"]["split_lines"]
    if split_lines is not None and lines > split_lines:
        langs = sorted({f["language"] for f in reviewable})
        groups += [{"id": f"core-{lang}", "aspects": list(CORE), "language": lang} for lang in langs]
        settings["min_severity"] = "major"
        notes.append(f"{lines} reviewable changed lines (over {split_lines}): the core Aspects are split by Language, "
                     "and only blocker and major Findings are reported.")
    else:
        groups.append({"id": "core", "aspects": list(CORE), "language": None})
    groups += [{"id": "security", "aspects": ["security"], "language": None},
               {"id": "docs-compliance", "aspects": ["docs-compliance"], "language": None}]
    groups += [{"id": a, "aspects": [a], "language": None} for a in TRIGGERED if a in hits]
    ran = set()
    for a in repo_cfg.get("repository_aspects", []):
        gid = "repo-" + a["id"]
        if gid not in hits:
            continue
        if len(groups) >= MAX_GROUPS:
            notes.append(f"Repository aspect '{a['name']}' was triggered but not run: at most {MAX_GROUPS} Aspect "
                         "groups run per Review.")
            continue
        groups.append({"id": gid, "aspects": [gid], "language": None})
        ran.add(gid)
    return groups, _aspects(repo_cfg, hits, ran), settings, notes


def _aspects(repo_cfg: dict, hits: dict, ran: set) -> list[dict]:
    rows = [{"id": a, "name": n, "triggered": a not in TRIGGERED or a in hits} for a, n in ASPECTS.items()]
    rows += [{"id": "repo-" + a["id"], "name": a["name"], "triggered": "repo-" + a["id"] in ran}
             for a in repo_cfg.get("repository_aspects", [])]
    return rows
