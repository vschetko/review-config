"""The `confirm` job: a second model run that keeps or drops each Candidate and judges earlier Findings (§10).

With nothing to confirm (no Candidates and no open earlier Findings) it makes no model call at all.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from crv import claude, prompt as prompt_mod
from crv.assess import model_run, summary, trees
from crv.gitrepo import Git
from crv.review import CONFIRMED_SCHEMA


def run(env: dict, runner=claude.default_runner) -> dict:
    context, results_dir, out = Path(env["CONTEXT_DIR"]), Path(env["RESULTS_DIR"]), Path(env["CONFIRM_FILE"])
    manifest = json.loads((context / "manifest.json").read_text(encoding="utf-8"))
    results = {}
    for g in manifest["groups"]:
        p = results_dir / f"{g['id']}.json"
        if p.is_file():
            results[g["id"]] = json.loads(p.read_text(encoding="utf-8"))
    head_dir, base_dir = trees(Path(env["REPO_DIR"]), Path(env["WORK_DIR"]), manifest)
    tree = Git(env["REPO_DIR"]).tree(manifest["head_sha"])
    data = prompt_mod.confirm_input(manifest, results, tree.text)
    if not data["candidates"] and not data["previous_open"]:
        res = {"status": "ok", "output": {"decisions": [], "previous": []}, "usage": {"turns": 0, "skipped": True}}
    else:
        (context / "confirm-input.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        res = model_run(manifest, "confirm", prompt_mod.confirm(manifest), "confirmed.schema.json",
                        CONFIRMED_SCHEMA.errors, {"/w/head": head_dir, "/w/base": base_dir, "/w/context": context},
                        env, runner)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res), encoding="utf-8")
    return res


def main() -> int:
    res = run(dict(os.environ))
    print(summary("confirm", res) if res["status"] != "ok" or "decisions" not in res["output"]
          else f"confirm: ok, {len(res['output']['decisions'])} decision(s), {res['usage'].get('turns', 0)} turn(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
