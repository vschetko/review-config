"""Central configuration (config/defaults.json). Repositories can't widen any of it."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES = ("lean", "full")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def load() -> dict:
    return json.loads((ROOT / "config" / "defaults.json").read_text(encoding="utf-8"))


def maintainers(cfg: dict, repo: str) -> set[str]:
    """Lower-cased logins allowed to start Reviews: the central list, or the repository owner."""
    names = cfg["maintainers"] or [repo.split("/")[0]]
    return {n.lower() for n in names}


def profile(cfg: dict, auth_mode: str) -> dict:
    """The Review profile the Auth mode selects (PLAN §3.1), with its name."""
    name = cfg["auth_profiles"][auth_mode]
    return {"name": name, **cfg["profiles"][name]}


def highest_limit(cfg: dict, key: str) -> int:
    """The largest value any profile allows; a repository may set a limit up to this, and the
    effective limit is the lower of the repository's and the active profile's."""
    return max(p["limits"][key] for p in cfg["profiles"].values())


def effective_limits(prof: dict, repo_limits: dict) -> dict:
    out = dict(prof["limits"])
    for key, value in repo_limits.items():
        out[key] = min(out[key], value)
    return out
