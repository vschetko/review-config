"""The read-only `gather` job: build the context directory and manifest every later job uses (§9).

Inputs come from the environment (fixed-format values from `gate`). Outputs:
- `<context>/manifest.json`: validated against schema/context-manifest.schema.json;
- `<context>/pr.json`, `tickets.json`, `ci.json`, `diff.patch`, `docs/…`, `docs-base/…`, `aspects/…`;
- `<context>/stop.json` instead, when the Review must not run (too large, bad repo config);
- job outputs `groups` (JSON list of group ids) and `stop`.
This job holds only a read token, so it never posts: `publish` reports stops.
"""
from __future__ import annotations

import json
import os
import re
import resource
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from crv import checks, classify as classify_mod, config as config_mod, docs as docs_mod, repoconfig, rounds, scope as scope_mod, tickets
from crv.gate import WORKFLOW_REF_RE, Inputs as GateInputs, count_runs, too_large_hint
from crv.github import GitHub, GitHubError
from crv.gitrepo import Git, check_sha, safe_relpath
from crv.review import MANIFEST_SCHEMA
from crv.sanitize import strip_invisible

PATCH_LIMIT = 2_000_000
TICKET_CHARS = 20_000
ANNOTATIONS = 50


class Stop(Exception):
    """The Review must not run; the message is shown on the PR by `publish`."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason, self.message = reason, message


def _limit_memory() -> None:
    # RLIMIT_DATA, not RLIMIT_AS: Go reserves large address ranges up front and dies under RLIMIT_AS.
    resource.setrlimit(resource.RLIMIT_DATA, (256 * 1024 * 1024, 256 * 1024 * 1024))


def yaml_to_json(yq: str, data: bytes) -> object:
    """Convert YAML with the pinned yq, memory- and time-limited (YAML alias bombs)."""
    if len(data) > repoconfig.MAX_BYTES:
        raise Stop("repo-config", f"`{repoconfig.PATH}` is larger than {repoconfig.MAX_BYTES // 1024} KB.")
    try:
        proc = subprocess.run([yq, "-o=json", "-p=yaml", "-"], input=data, capture_output=True, timeout=10,
                              preexec_fn=_limit_memory, env={"PATH": "/usr/bin:/bin", "GOMEMLIMIT": "200MiB"})
    except subprocess.TimeoutExpired:
        raise Stop("repo-config", f"`{repoconfig.PATH}` could not be parsed in time.") from None
    if proc.returncode != 0 or len(proc.stdout) > 1_000_000:
        raise Stop("repo-config", f"`{repoconfig.PATH}` is not valid YAML.")
    text = proc.stdout.decode("utf-8", "replace").strip()
    return json.loads(text) if text and text != "null" else None


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    else:
        path.write_text(data, encoding="utf-8")


def _write_tree(base: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        if safe_relpath(rel):
            _write(base / rel, strip_invisible(text))


def fetch_tickets(gh: GitHub, repo: str, numbers: list[int], maintainers: set[str]) -> list[dict]:
    out = []
    for n in numbers:
        try:
            issue = gh.request("GET", f"/repos/{repo}/issues/{n}")
        except GitHubError:
            continue
        if issue.get("pull_request"):
            continue
        parts = [tickets.strip_html_comments(issue.get("body") or "")]
        for c in gh.paginate(f"/repos/{repo}/issues/{n}/comments", limit=100):
            if ((c.get("user") or {}).get("login") or "").lower() in maintainers:
                parts.append(tickets.strip_html_comments(c.get("body") or ""))
        body = strip_invisible("\n\n---\n\n".join(p for p in parts if p.strip()))[:TICKET_CHARS]
        out.append({"number": n, "title": strip_invisible(issue.get("title") or "")[:300],
                    "labels": [lab.get("name", "")[:50] for lab in issue.get("labels", [])][:20], "text": body})
    return out


def fetch_ci(gh: GitHub, repo: str, head: str, run_id: int) -> list[dict]:
    out, budget = [], ANNOTATIONS
    for cr in gh.paginate(f"/repos/{repo}/commits/{head}/check-runs", key="check_runs", limit=200):
        if f"/actions/runs/{run_id}/" in (cr.get("details_url") or "") + "/":
            continue   # this Review's own jobs
        entry = {"name": strip_invisible(cr.get("name") or "")[:100], "status": cr.get("status"),
                 "conclusion": cr.get("conclusion"), "annotations": []}
        if cr.get("conclusion") in ("failure", "timed_out") and budget > 0:
            for a in gh.paginate(f"/repos/{repo}/check-runs/{cr['id']}/annotations", limit=budget):
                entry["annotations"].append({"path": str(a.get("path") or "")[:300], "line": a.get("start_line"),
                                             "message": strip_invisible(str(a.get("message") or ""))[:300]})
                budget -= 1
        out.append(entry)
    return out


RELEASE_TAG_RE = re.compile(r"^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")


def pin_drift(gh: GitHub, reviewer_repo: str, reviewer_sha: str) -> str | None:
    """A note when the caller's pinned reviewer is behind (or off) the latest release (S8 fallback).
    Never fails the run: any error means no note."""
    if not REPO_RE.match(reviewer_repo or ""):
        return None
    try:
        tag = gh.request("GET", f"/repos/{reviewer_repo}/releases/latest").get("tag_name", "")
        if not RELEASE_TAG_RE.match(tag):
            return None
        status = gh.request("GET", f"/repos/{reviewer_repo}/compare/{check_sha(reviewer_sha)}...{tag}").get("status")
    except (GitHubError, ValueError, AttributeError):
        return None
    if status == "ahead":
        return (f"This repository pins the reviewer at `{reviewer_sha[:12]}`, which is behind the latest release {tag}. "
                "Bump the pin in the caller workflow.")
    if status == "diverged":
        return (f"This repository pins the reviewer at `{reviewer_sha[:12]}`, which is not part of the latest release "
                f"{tag}. Pin a release commit in the caller workflow.")
    return None


def run(gh: GitHub, git: Git, env: dict, cfg: dict, context: Path, base_dir: Path, now: datetime) -> dict:
    repo, pr_number = env["GITHUB_REPOSITORY"], int(env["PR"])
    head, base = check_sha(env["HEAD_SHA"]), check_sha(env["BASE_SHA"])
    run_id = int(env["GITHUB_RUN_ID"])
    maintainers = config_mod.maintainers(cfg, repo)
    workflow_ref = env["GITHUB_WORKFLOW_REF"]
    m = WORKFLOW_REF_RE.match(workflow_ref)
    if not m:
        raise ValueError("cannot tell the calling workflow from GITHUB_WORKFLOW_REF")
    workflow_path = m.group(1)

    pr = gh.request("GET", f"/repos/{repo}/pulls/{pr_number}")
    if pr["head"]["sha"] != head:
        notes_moved = [f"The pull request moved on to `{pr['head']['sha'][:12]}` during this run; "
                       f"`{head[:12]}` was reviewed."]
    else:
        notes_moved = []
    if git.run("rev-parse", "HEAD").decode().strip() != head:
        raise ValueError("the checkout is not at the head SHA gate approved")
    if not git.has_commit(base):
        raise ValueError("the base commit is missing from the checkout")
    merge_base = git.merge_base(base, head)
    head_tree, base_tree = git.tree(head), git.tree(base)

    # Repo config from the default branch tip (A9).
    repo_info = gh.request("GET", f"/repos/{repo}")
    branch = gh.request("GET", f"/repos/{repo}/branches/{repo_info['default_branch']}")
    default_sha = check_sha(branch["commit"]["sha"])
    if not git.has_commit(default_sha):
        raise ValueError("the default branch tip is missing from the checkout")
    default_tree = git.tree(default_sha)
    raw_cfg = default_tree.read(repoconfig.PATH, max_bytes=10 * repoconfig.MAX_BYTES)
    repo_cfg, errors = repoconfig.validate(yaml_to_json(env["YQ"], raw_cfg) if raw_cfg is not None else None, cfg,
                                           default_tree.exists)
    if errors:
        raise Stop("repo-config", "The repository config is invalid:\n\n" + "\n".join(f"- {e}" for e in errors[:20]))

    prof = config_mod.profile(cfg, env["AUTH_MODE"])
    limits = config_mod.effective_limits(prof, repo_cfg["limits"])
    if env.get("STUB_MODELS") != "true" and any(limits[k] < prof["limits"][k] for k in repo_cfg["limits"]):
        gin = GateInputs(repo=repo, run_id=run_id, run_url="", workflow_ref=workflow_ref, auth_mode="", has_oauth_token=False,
                         has_api_key=False)
        per_pr, per_repo, _ = count_runs(gh, gin, pr, now)
        if per_pr >= limits["per_pr_24h"] or per_repo >= limits["per_repo_24h"]:
            raise Stop("rate-limited", "Rate limit reached: this repository's config allows "
                                       f"{limits['per_pr_24h']} Reviews per pull request and {limits['per_repo_24h']} "
                                       "per repository in 24 hours.")

    # Diff and files.
    changes, patch = git.diff(merge_base, head)
    paths = [c.path for c in changes]
    generated = git.attr("linguist-generated", base, paths)
    files = classify_mod.classify(changes, head_tree.read, generated, repo_cfg)
    reviewable_lines = sum(f["additions"] + f["deletions"] for f in files if f["reviewable"])
    if reviewable_lines > limits["max_changed_lines"]:
        raise Stop("too-large", f"This pull request has {reviewable_lines} reviewable changed lines (limit "
                                f"{limits['max_changed_lines']} for the {prof['name']} profile). "
                                + too_large_hint(prof, cfg))
    hits = classify_mod.triggered(files, head_tree.read, repo_cfg)
    groups, aspects, settings, notes = classify_mod.matrix(files, hits, repo_cfg, prof)
    settings["nits"] = repo_cfg["nits"]

    # PR text, Tickets, Docs, CI.
    pr_text = {"title": strip_invisible(pr.get("title") or "")[:500],
               "body": strip_invisible(tickets.strip_html_comments(pr.get("body") or ""))[:20_000],
               "branch": strip_invisible(pr["head"].get("ref") or "")[:250],
               "author": (pr.get("user") or {}).get("login")}
    ticket_list = fetch_tickets(gh, repo, tickets.references(pr.get("body"), pr["head"].get("ref") or ""), maintainers)
    docs = docs_mod.select(head_tree.paths(), head_tree.text, base_tree.text, files,
                           pr_text["body"] + "\n" + "\n".join(t["text"] for t in ticket_list), repo_cfg["docs"]["include"],
                           budget=prof["docs_budget"])
    if docs["skipped"]:
        notes.append(f"{len(docs['skipped'])} Doc(s) over the Docs budget were not checked.")
    ci = fetch_ci(gh, repo, head, run_id)

    # Previous Round (I10) and deterministic Findings.
    state, round_notes = rounds.find_state(gh, repo, pr_number, workflow_path, run_id)
    notes += round_notes
    previous = None
    if state:
        nodes = rounds.threads(gh, repo, pr_number)
        issue_comments = list(gh.paginate(f"/repos/{repo}/issues/{pr_number}/comments", limit=1000))
        by_id, acks = rounds.acknowledgements(nodes, issue_comments, maintainers)
        prev_head = state["head"]
        changed_since = git.changed_paths(prev_head, head) if git.has_commit(prev_head) else None
        previous = {"round": state["round"], "run_id": int(state["run"]), "reviewed_sha": prev_head,
                    "assessed": rounds.assessed(state),
                    "findings": rounds.previous_findings(state, by_id, acks, changed_since, head_tree.text)}
    deterministic = checks.bidi(files, head_tree.text) + checks.regeneration(repo_cfg["generated"], files)
    drift = pin_drift(gh, env.get("REVIEWER_REPO", ""), env["REVIEWER_SHA"])
    if drift:
        notes.append(drift)

    # Scope (§14): only what changed since the previous Round, when that is safe.
    running = [a for g in groups for a in g["aspects"]]
    if previous and not git.has_commit(previous["reviewed_sha"]):
        notes.append(f"The previous reviewed commit `{previous['reviewed_sha'][:12]}` is no longer in the history "
                     "(rebase or force-push), so the whole pull request is reviewed again.")
    kind, since, scope_note = scope_mod.decide(
        previous if previous and git.has_commit(previous["reviewed_sha"]) else None, head,
        git.is_ancestor, running)
    if scope_note:
        notes.append(scope_note)
    reviewable = {f["path"]: f for f in files if f["reviewable"] and f["status"] != "deleted"}
    targets = {p: f["hunks"] for p, f in reviewable.items()}
    scope_patch = None
    if kind == "incremental":
        inter, inter_patch = git.diff(since, head)
        targets = {c.path: [[h.new_start, h.new_count] for h in c.hunks] for c in inter
                   if c.path in reviewable and c.hunks}
        if not targets:
            kind = "none"
        else:
            scope_patch = inter_patch
    if kind == "none":
        groups = []
        targets = {}

    manifest = {
        "version": 1, "repo": repo, "pr": pr_number, "run_id": run_id,
        "run_url": f"https://github.com/{repo}/actions/runs/{run_id}", "reviewer_sha": check_sha(env["REVIEWER_SHA"]),
        "round": previous["round"] + 1 if previous else 1, "base_sha": base, "merge_base": merge_base, "head_sha": head,
        "auth_mode": env["AUTH_MODE"], "dry_run": env.get("DRY_RUN") == "true",
        "profile": {"name": prof["name"], "assess": {k: prof["assess"][k] for k in ("model", "effort")},
                    "confirm": {k: prof["confirm"][k] for k in ("model", "effort")}},
        "scope": {"kind": kind, "since": since if kind != "full" else None},
        "settings": settings, "files": files, "groups": groups, "aspects": aspects,
        "docs": {k: docs[k] for k in ("shortlist", "skipped", "changed")},
        "skipped": [n[:300] for n in notes_moved + notes], "previous": previous, "deterministic": deterministic,
    }
    errors = MANIFEST_SCHEMA.errors(manifest)
    if errors:
        raise ValueError("gather built an invalid manifest: " + "; ".join(errors[:5]))

    _write(context / "pr.json", pr_text)
    _write(context / "tickets.json", ticket_list)
    _write(context / "ci.json", ci)
    _write(context / "diff.patch", strip_invisible(patch[:PATCH_LIMIT].decode("utf-8", "replace")))
    if scope_patch is not None:
        _write(context / "scope.patch", strip_invisible(scope_patch[:PATCH_LIMIT].decode("utf-8", "replace")))
    if prof["context_lines"] and targets:
        text, cut = scope_mod.diff_context(targets, head_tree.text, prof["context_lines"])
        _write(context / "diff-context.md", strip_invisible(text))
        if cut:
            manifest["skipped"].append(f"{cut} file(s) left out of the diff context for size; the model can still read them.")
    _write_tree(context / "docs", docs["texts"])
    _write_tree(context / "docs-base", docs["base_texts"])
    for a in repo_cfg["repository_aspects"]:
        if "repo-" + a["id"] in {g["id"] for g in groups}:
            _write(context / "aspects" / f"{a['id']}.md", default_tree.text(a["instructions"]) or "")
    git.worktree(base_dir, base)
    _write(context / "manifest.json", manifest)
    return manifest


def main() -> int:
    env = dict(os.environ)
    context = Path(env["CONTEXT_DIR"])
    context.mkdir(parents=True, exist_ok=True)
    out = {"stop": "false", "groups": "[]"}
    try:
        manifest = run(GitHub(env["GH_TOKEN"]), Git(env["REPO_DIR"]), env, config_mod.load(), context,
                       Path(env["BASE_DIR"]), datetime.now(timezone.utc))
        ids = [g["id"] for g in manifest["groups"]]
        if not all(re.fullmatch(r"[a-z0-9-]{1,40}", i) for i in ids):
            raise ValueError("bad group id")
        out["groups"] = json.dumps(ids)
        print(f"gather: round {manifest['round']}, {len(manifest['files'])} files, groups {ids}")
    except Stop as s:
        _write(context / "stop.json", {"reason": s.reason, "message": s.message})
        out["stop"] = "true"
        print(f"gather: stop ({s.reason})")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        for k, v in out.items():
            fh.write(f"{k}={v}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
