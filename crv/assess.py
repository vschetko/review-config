"""The `assess` job: one Aspect group, one model run, one result file (PLAN §10).

Environment: GROUP, CONTEXT_DIR, RESULTS_DIR, REPO_DIR (target repo checked out at the head), WORK_DIR,
and the one credential the Auth mode needs. A failure is recorded as data in the result file, never
as a crash, so `publish` can show it on the Scorecard (I7).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from crv import claude, config as config_mod, prompt as prompt_mod
from crv.gitrepo import Git, check_sha
from crv.review import CANDIDATES_SCHEMA, SCHEMA_DIR

MOUNTS = ("/w/head", "/w/base", "/w/context")


def trees(repo_dir: Path, work: Path, manifest: dict) -> tuple[Path, Path]:
    """Clean worktrees of the reviewed head and the base tip, outside the checkout."""
    git = Git(repo_dir)
    head, base = check_sha(manifest["head_sha"]), check_sha(manifest["base_sha"])
    if git.run("rev-parse", "HEAD").decode().strip() != head:
        raise ValueError("the checkout is not at the reviewed head")
    head_dir, base_dir = work / "head", work / "base"
    if not head_dir.exists():
        git.worktree(head_dir, head)
    if not base_dir.exists():
        git.worktree(base_dir, base)
    return head_dir, base_dir


def job_settings(manifest: dict, kind: str) -> dict:
    prof = config_mod.profile(config_mod.load(), manifest["auth_mode"])
    job = prof[kind]
    if {k: job[k] for k in ("model", "effort")} != manifest["profile"][kind]:
        raise ValueError("the manifest's profile does not match this reviewer's config")
    return job


def model_run(manifest: dict, kind: str, prompt: str, schema_file: str, schema_errors, dirs: dict[str, Path],
              env: dict, runner=claude.default_runner) -> dict:
    name = claude.CREDENTIALS[manifest["auth_mode"]]
    credential = env.get(name, "")
    if not credential:
        return claude.result(claude.Outcome("credential_missing", detail=f"{name} is empty"))
    schema = json.loads((SCHEMA_DIR / schema_file).read_text(encoding="utf-8"))
    argv = claude.docker_args({str(dirs[m]): m for m in MOUNTS}, name) + \
        claude.cli_args(prompt, schema, job_settings(manifest, kind), list(MOUNTS))
    docker_env = {"PATH": env.get("PATH", "/usr/bin:/bin"), "HOME": env.get("HOME", "/tmp"), name: credential}
    return claude.result(claude.run(argv, docker_env, credential, schema_errors, runner=runner))


def run(env: dict, runner=claude.default_runner) -> dict:
    context, results = Path(env["CONTEXT_DIR"]), Path(env["RESULTS_DIR"])
    manifest = json.loads((context / "manifest.json").read_text(encoding="utf-8"))
    group = env["GROUP"]
    if not re.fullmatch(r"[a-z0-9-]{1,40}", group) or group not in {g["id"] for g in manifest["groups"]}:
        raise ValueError("unknown group")
    head_dir, base_dir = trees(Path(env["REPO_DIR"]), Path(env["WORK_DIR"]), manifest)

    def instructions(aspect_id: str) -> str | None:
        p = context / "aspects" / f"{aspect_id}.md"
        return p.read_text(encoding="utf-8") if p.is_file() else None

    text = prompt_mod.assess(manifest, group, instructions)
    res = model_run(manifest, "assess", text, "candidates.schema.json", CANDIDATES_SCHEMA.errors,
                    {"/w/head": head_dir, "/w/base": base_dir, "/w/context": context}, env, runner)
    results.mkdir(parents=True, exist_ok=True)
    (results / f"{group}.json").write_text(json.dumps(res), encoding="utf-8")
    return res


def summary(name: str, res: dict) -> str:
    u = res.get("usage") or {}
    cls = "ok" if res["status"] == "ok" else res["failure"]["class"]
    found = len(res["output"]["candidates"]) if res["status"] == "ok" else 0
    cost = u.get("cost_usd")
    detail = "" if res["status"] == "ok" else res["failure"].get("detail") or ""
    return f"{name}: {cls}, {found} Candidate(s), {u.get('turns', 0)} turn(s)" + \
        (f", ~${cost:.2f} API-equivalent" if isinstance(cost, (int, float)) else "") + \
        (f" ({detail})" if detail else "")


def main() -> int:
    res = run(dict(os.environ))
    print(summary(f"assess {os.environ['GROUP']}", res))   # never the model's text
    return 0


if __name__ == "__main__":
    sys.exit(main())
