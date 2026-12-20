"""The repository's own `.github/claude-review.yml`, read from the default branch tip (A9).

`gather` converts the YAML to JSON with the pinned `yq`; this module validates that JSON strictly
and returns it with defaults filled in. Every problem is reported with an exact message; a repo
config can only narrow what the reviewer does, never widen it.
"""
from __future__ import annotations

from pathlib import Path

from crv.config import highest_limit
from crv.globs import validate as validate_globs
from crv.schema import Schema

SCHEMA = Schema.load(Path(__file__).resolve().parent.parent / "config" / "repo-config.schema.json")
PATH = ".github/claude-review.yml"
MAX_BYTES = 64 * 1024
DEFAULTS = {"nits": False, "docs": {"include": []}, "skip": [], "generated": [], "triggers": {},
            "repository_aspects": [], "limits": {}}


def validate(cfg, central: dict, exists_on_default) -> tuple[dict, list[str]]:
    """`exists_on_default(path)` says whether a file exists on the default branch tip."""
    if cfg is None:
        cfg = {}
    errors = [f"{PATH}: {e}" for e in SCHEMA.errors(cfg)]
    if errors:
        return {}, errors
    out = {**DEFAULTS, **cfg}
    out["docs"] = {"include": [], **out["docs"]}
    patterns = list(out["docs"]["include"]) + list(out["skip"])
    patterns += [g["source"] for g in out["generated"]]
    for t in out["triggers"].values():
        patterns += t.get("add", []) + t.get("replace", [])
    for a in out["repository_aspects"]:
        patterns += a["paths"]
    errors += [f"{PATH}: {e}" for e in validate_globs(patterns)]
    ids = [a["id"] for a in out["repository_aspects"]]
    if len(ids) != len(set(ids)):
        errors.append(f"{PATH}: repository_aspects ids must be unique")
    for a in out["repository_aspects"]:
        p = a["instructions"]
        if p.startswith("/") or ".." in p.split("/") or not exists_on_default(p):
            errors.append(f"{PATH}: repository aspect '{a['id']}': instructions file '{p}' is missing on the default branch")
    for key, value in out["limits"].items():
        top = highest_limit(central, key)
        if value > top:
            errors.append(f"{PATH}: limits.{key} = {value} is above the highest central limit {top}; "
                          "a repository may only lower it")
    return (out if not errors else {}), errors
