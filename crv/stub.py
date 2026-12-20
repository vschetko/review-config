"""Phase-2 stand-ins for the model jobs: deterministic output from the manifest, no model call.

`python3 -m crv.stub assess` writes `$RESULTS_DIR/<group>.json`; `python3 -m crv.stub confirm` writes
`$CONFIRM_FILE`. For end-to-end tests the PR body can inject failures with lines such as
`crv-stub: fail security` or `crv-stub: fail confirm`. Replaced by the real jobs in phase 3.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

GROUP_RE = re.compile(r"^[a-z0-9-]{1,40}$")
INJECT_RE = re.compile(r"(?m)^crv-stub: fail ([a-z0-9-]{1,40})\s*$")


def _injected(context: Path) -> set[str]:
    try:
        body = json.loads((context / "pr.json").read_text(encoding="utf-8"))["body"]
    except (OSError, ValueError, KeyError):
        return set()
    return set(INJECT_RE.findall(body or ""))


def assess(manifest: dict, group: str, fail: set[str]) -> dict:
    if group in fail:
        return {"status": "failed", "failure": {"class": "injected", "message": "stub failure injected by the PR body"}}
    g = next(g for g in manifest["groups"] if g["id"] == group)
    aspect = g["aspects"][0]
    target = next((f for f in manifest["files"] if f["reviewable"] and f["hunks"] and f["status"] != "deleted"), None)
    candidates = []
    if target:
        line = target["hunks"][0][0]
        candidates.append({"aspect": aspect, "kind": "defect", "severity": "minor",
                           "title": f"[stub] Example Finding from the {group} group",
                           "description": "Phase 2 stand-in output: no model was called. This checks the pipeline end to end.",
                           "path": target["path"], "line": line, "start_line": None, "evidence": "stub",
                           "failure_scenario": None, "source": None, "suggestion": None})
    docs = []
    if aspect == "docs-compliance":
        docs = [{"doc": d, "status": "not-applicable", "note": "Stub: not checked."} for d in manifest["docs"]["shortlist"][:5]]
    return {"status": "ok", "output": {"candidates": candidates, "docs_compliance": docs}}


def confirm(manifest: dict, results: dict, fail: set[str]) -> dict:
    if "confirm" in fail:
        return {"status": "failed", "failure": {"class": "injected", "message": "stub failure injected by the PR body"}}
    previous = (manifest.get("previous") or {}).get("findings", [])
    decisions = []
    for gid, res in sorted(results.items()):
        if res.get("status") != "ok":
            continue
        for n, c in enumerate(res["output"]["candidates"], 1):
            same = next((p["id"] for p in previous if p["status"] == "open" and p["title"] == c["title"][:120]), None)
            decisions.append({"candidate": f"{gid}:{n}", "verdict": "confirm", "final_severity": c["severity"],
                              "merged_into": None, "previous_id": same, "reason": "stub"})
    prev = [{"id": p["id"], "status": "fixed" if p["evidence"]["file_changed"] else "open", "reason": "stub"}
            for p in previous if p["status"] == "open"]
    return {"status": "ok", "output": {"decisions": decisions, "previous": prev}}


def main(argv: list[str]) -> int:
    context = Path(os.environ.get("CONTEXT_DIR", "context"))
    manifest = json.loads((context / "manifest.json").read_text(encoding="utf-8"))
    fail = _injected(context)
    if argv[1:] == ["assess"]:
        group = os.environ["GROUP"]
        if not GROUP_RE.match(group) or group not in {g["id"] for g in manifest["groups"]}:
            raise SystemExit("unknown group")
        out = Path(os.environ["RESULTS_DIR"]) / f"{group}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(assess(manifest, group, fail)), encoding="utf-8")
    elif argv[1:] == ["confirm"]:
        results_dir = Path(os.environ["RESULTS_DIR"])
        results = {g["id"]: json.loads(p.read_text()) for g in manifest["groups"]
                   if (p := results_dir / f"{g['id']}.json").exists()}
        out = Path(os.environ["CONFIRM_FILE"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(confirm(manifest, results, fail)), encoding="utf-8")
    else:
        raise SystemExit("usage: python3 -m crv.stub assess|confirm")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
