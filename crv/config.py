"""Central configuration (config/defaults.json). Repositories can't widen any of it."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load() -> dict:
    return json.loads((ROOT / "config" / "defaults.json").read_text(encoding="utf-8"))


def maintainers(cfg: dict, repo: str) -> set[str]:
    """Lower-cased logins allowed to start Reviews: the central list, or the repository owner."""
    names = cfg["maintainers"] or [repo.split("/")[0]]
    return {n.lower() for n in names}
