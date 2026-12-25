"""The `gate` job: decide whether this trigger may start a Review, then claim it (I1, I5, A6, A7).

Order matters:
1. Checks that need no side effects: event shape, Maintainer, open same-repo PR, label still present.
   Any failure here exits quietly: nothing is posted, so strangers and duplicates can't make noise.
2. Checks that end with a visible message: commit ID format, Auth mode and secret, rate limits, size.
3. Claim: remove both review labels, set status `pending`.

Only IDs and fixed-format values leave this job (I4): see `OUTPUT_FORMATS`.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

from crv import config as config_mod
from crv.files import is_lockfile
from crv.github import GitHub
from crv.gitrepo import SHA_PATTERN, is_sha

OUTPUT_FORMATS = {
    "proceed": r"true|false", "pr": r"[0-9]{1,10}", "head_sha": SHA_PATTERN, "base_sha": SHA_PATTERN,
    "auth_mode": r"subscription|api", "reason": r"[a-z0-9-]{1,40}",
}
WORKFLOW_REF_RE = re.compile(r"^[^/]+/[^/]+/(\.github/workflows/[A-Za-z0-9._-]+\.ya?ml)@")


@dataclass
class Gate:
    proceed: bool
    reason: str
    pr: int | None = None
    head_sha: str | None = None
    base_sha: str | None = None
    auth_mode: str | None = None
    actions: list[str] = field(default_factory=list)   # side effects taken, for the log and tests

    def outputs(self) -> dict[str, str]:
        out = {"proceed": "true" if self.proceed else "false", "reason": self.reason}
        if self.proceed:
            out.update(pr=str(self.pr), head_sha=self.head_sha, base_sha=self.base_sha, auth_mode=self.auth_mode)
        for k, v in out.items():
            if not re.fullmatch(OUTPUT_FORMATS[k], v):
                raise ValueError(f"output {k} has an unexpected format")
        return out


@dataclass
class Inputs:
    repo: str
    run_id: int
    run_url: str
    workflow_ref: str
    auth_mode: str
    has_oauth_token: bool
    has_api_key: bool
    stub_models: bool = False   # stand-ins run instead of the model, so no credential is needed


def check_event(event: dict, inputs: Inputs, cfg: dict) -> str | None:
    """Quiet checks on the event itself. Return a reason to stop, or None."""
    labels = set(cfg["labels"].values())
    if event.get("action") != "labeled" or (event.get("label") or {}).get("name") not in labels:
        return "not-a-review-label"
    if (event.get("repository") or {}).get("full_name") != inputs.repo:
        return "wrong-repository"
    sender = event.get("sender") or {}
    if sender.get("type") != "User":
        return "sender-not-a-user"
    if str(sender.get("login", "")).lower() not in config_mod.maintainers(cfg, inputs.repo):
        return "sender-not-a-maintainer"
    if not isinstance((event.get("pull_request") or {}).get("number"), int):
        return "no-pull-request"
    return None


def check_pr(pr: dict, label: str, inputs: Inputs) -> str | None:
    if pr.get("state") != "open":
        return "pr-not-open"
    if ((pr.get("head") or {}).get("repo") or {}).get("full_name") != inputs.repo:
        return "pr-from-fork"
    if label not in {lab.get("name") for lab in pr.get("labels", [])}:
        return "duplicate-run"   # an earlier run already claimed this label (I5)
    return None


def auth_problem(label: str, inputs: Inputs, cfg: dict) -> tuple[str, str | None]:
    """The Auth mode to use, and a message naming what is missing, if anything."""
    mode = "api" if label == cfg["labels"]["api"] else inputs.auth_mode
    if mode not in ("subscription", "api"):
        return mode, ("The repository variable `CLAUDE_REVIEW_AUTH` must be `subscription` or `api`; "
                      "any other value is refused.")
    if inputs.stub_models:
        return mode, None
    if mode == "subscription" and not inputs.has_oauth_token:
        return mode, ("Subscription mode needs the secret `CLAUDE_CODE_OAUTH_TOKEN`. Create it with `claude setup-token` "
                      "(tokens last one year) and set it as a repository secret.")
    if mode == "api" and not inputs.has_api_key:
        return mode, "API mode needs the secret `ANTHROPIC_API_KEY`."
    return mode, None


def too_large_hint(prof: dict, cfg: dict) -> str:
    if prof["name"] == "lean":
        return (f"Split it into smaller pull requests, or use the `{cfg['labels']['api']}` label "
                "(API mode reviews larger pull requests).")
    return "Split it into smaller pull requests."


def count_runs(gh: GitHub, inputs: Inputs, pr: dict, now: datetime) -> tuple[int, int, datetime | None]:
    """Runs of the calling workflow in the last 24h that got past its `if:` (this run excluded).
    Returns (for this PR, for the repo, when the oldest PR run leaves the window)."""
    m = WORKFLOW_REF_RE.match(inputs.workflow_ref)
    if not m:
        raise ValueError("cannot tell the calling workflow from GITHUB_WORKFLOW_REF")
    since = now - timedelta(hours=24)
    workflow = PurePosixPath(m.group(1)).name
    per_pr, per_repo, oldest = 0, 0, None
    for run in gh.paginate(f"/repos/{inputs.repo}/actions/workflows/{workflow}/runs",
                           {"created": f">={since.strftime('%Y-%m-%dT%H:%M:%SZ')}", "event": "pull_request"},
                           key="workflow_runs", limit=1000):
        if run["id"] == inputs.run_id or run.get("conclusion") in ("skipped", "cancelled"):
            continue
        created = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if created < since:
            continue
        per_repo += 1
        numbers = {p.get("number") for p in run.get("pull_requests") or []}
        if pr["number"] in numbers or run.get("head_sha") == pr["head"]["sha"] and not numbers:
            per_pr += 1
            oldest = created if oldest is None or created < oldest else oldest
    return per_pr, per_repo, (oldest + timedelta(hours=24)) if oldest else None


def changed_lines(gh: GitHub, inputs: Inputs, number: int, max_files: int) -> tuple[int, int]:
    """(files, changed lines excluding lockfiles). Gather recomputes the exact reviewable count."""
    files, lines = 0, 0
    for f in gh.paginate(f"/repos/{inputs.repo}/pulls/{number}/files", limit=max_files + 1):
        files += 1
        if not is_lockfile(f["filename"]):
            lines += int(f.get("changes", 0))
    return files, lines


def _comment(gh: GitHub, inputs: Inputs, number: int, text: str, g: Gate) -> None:
    gh.request("POST", f"/repos/{inputs.repo}/issues/{number}/comments",
               {"body": f"## Claude review · not started\n\n{text}\n\n[Run log]({inputs.run_url})"})
    g.actions.append("comment")


def _remove_labels(gh: GitHub, inputs: Inputs, number: int, cfg: dict, g: Gate) -> None:
    for name in cfg["labels"].values():
        gh.request("DELETE", f"/repos/{inputs.repo}/issues/{number}/labels/{name}", ok=(404,))
    g.actions.append("labels-removed")


def _status(gh: GitHub, inputs: Inputs, sha: str, state: str, description: str, cfg: dict, g: Gate) -> None:
    gh.request("POST", f"/repos/{inputs.repo}/statuses/{sha}",
               {"state": state, "context": cfg["status_context"], "description": description[:140],
                "target_url": inputs.run_url})
    g.actions.append(f"status-{state}")


def run(gh: GitHub, event: dict, inputs: Inputs, cfg: dict, now: datetime) -> Gate:
    reason = check_event(event, inputs, cfg)
    if reason:
        return Gate(False, reason)
    number = event["pull_request"]["number"]
    label = event["label"]["name"]
    pr = gh.request("GET", f"/repos/{inputs.repo}/pulls/{number}")
    reason = check_pr(pr, label, inputs)
    if reason:
        return Gate(False, reason, pr=number)
    if not all(is_sha((pr.get(key) or {}).get("sha")) for key in ("head", "base")):
        # Visible, or a green run hides that nothing was reviewed. There is no SHA to set a status on, so
        # `main` fails the job instead. The value itself is never repeated (I4).
        g = Gate(False, "bad-sha", pr=number)
        _remove_labels(gh, inputs, number, cfg, g)
        _comment(gh, inputs, number, "GitHub returned a commit ID in a format the reviewer doesn't support, "
                                     "so it can't tell which commit to review.", g)
        return g

    g = Gate(False, "", pr=number, head_sha=pr["head"]["sha"], base_sha=pr["base"]["sha"])
    mode, problem = auth_problem(label, inputs, cfg)
    if problem:
        g.reason = "auth-config"
        _remove_labels(gh, inputs, number, cfg, g)
        _comment(gh, inputs, number, problem, g)
        _status(gh, inputs, g.head_sha, "error", "Review not started: Auth mode configuration", cfg, g)
        return g
    prof = config_mod.profile(cfg, mode)
    limits = prof["limits"]
    # The rate limits protect Claude usage; stand-in runs use none (no secret, no model call), so they
    # don't count against them. They stay Maintainer-only and claim the label first (I1, I5).
    per_pr, per_repo, next_at = (0, 0, None) if inputs.stub_models else count_runs(gh, inputs, pr, now)
    if per_pr >= limits["per_pr_24h"] or per_repo >= limits["per_repo_24h"]:
        g.reason = "rate-limited"
        scope = (f"this pull request has had {per_pr} Reviews in the last 24 hours (limit {limits['per_pr_24h']})"
                 if per_pr >= limits["per_pr_24h"] else
                 f"this repository has had {per_repo} Reviews in the last 24 hours (limit {limits['per_repo_24h']})")
        when = f" The next Review on this pull request is allowed after {next_at:%Y-%m-%d %H:%M} UTC." \
            if next_at and per_pr >= limits["per_pr_24h"] else ""
        _remove_labels(gh, inputs, number, cfg, g)
        _comment(gh, inputs, number, f"Rate limit reached: {scope}.{when}", g)
        return g
    files, lines = changed_lines(gh, inputs, number, limits["max_files"])
    if files > limits["max_files"] or lines > limits["max_changed_lines"]:
        g.reason = "too-large"
        _remove_labels(gh, inputs, number, cfg, g)
        _comment(gh, inputs, number,
                 f"This pull request is too large to review: {files} files and {lines} changed lines outside "
                 f"lockfiles (limits for the {prof['name']} profile: {limits['max_files']} files, "
                 f"{limits['max_changed_lines']} lines). " + too_large_hint(prof, cfg), g)
        return g

    _remove_labels(gh, inputs, number, cfg, g)
    _status(gh, inputs, g.head_sha, "pending", "Claude review running", cfg, g)
    g.proceed, g.reason, g.auth_mode = True, "ok", mode
    return g


def inputs_from_env(env: dict) -> Inputs:
    repo = env["GITHUB_REPOSITORY"]
    run_id = int(env["GITHUB_RUN_ID"])
    return Inputs(repo=repo, run_id=run_id, run_url=f"https://github.com/{repo}/actions/runs/{run_id}",
                  workflow_ref=env["GITHUB_WORKFLOW_REF"], auth_mode=env.get("AUTH_MODE", ""),
                  has_oauth_token=env.get("HAS_OAUTH_TOKEN") == "true", has_api_key=env.get("HAS_API_KEY") == "true",
                  stub_models=env.get("STUB_MODELS") == "true")


def main() -> int:
    env = os.environ
    with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    g = run(GitHub(env["GH_TOKEN"]), event, inputs_from_env(env), config_mod.load(), datetime.now(timezone.utc))
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        for k, v in g.outputs().items():
            fh.write(f"{k}={v}\n")
    print(f"gate: proceed={g.proceed} reason={g.reason} actions={','.join(g.actions) or 'none'}")
    if g.reason == "auth-config":
        print("::error::Review not started: Auth mode configuration (see the PR comment)")
    if g.reason == "bad-sha":
        print("::error::Review not started: unsupported commit ID format (see the PR comment)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
