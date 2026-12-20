"""The `publish` job: post the Review (or say why there isn't one) and set the final status (§11, I5, I11).

Inputs: the context artifact from gather, one result file per Aspect group, the confirm output, and
the results of the earlier jobs. Every path through this module ends in exactly one visible outcome:
a review, a "not run" comment or a failure comment, and a final status. A crash is handled by the
workflow's `if: failure()` step, which runs `python3 -m crv.publish --fail`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from crv import config as config_mod, render, state as state_codec
from crv.github import GitHub, GitHubError
from crv.gitrepo import check_sha
from crv.review import Review, build

STATUS_DESC = 140


class Env:
    def __init__(self, env: dict):
        self.repo = env["GITHUB_REPOSITORY"]
        self.pr = int(env["PR"])
        self.head = check_sha(env["HEAD_SHA"])
        self.run_id = int(env["GITHUB_RUN_ID"])
        self.run_url = f"https://github.com/{self.repo}/actions/runs/{self.run_id}"
        self.context = Path(env.get("CONTEXT_DIR", "context"))
        self.results = Path(env.get("RESULTS_DIR", "results"))
        self.confirm = Path(env.get("CONFIRM_FILE", "confirm/confirm.json"))
        self.gather_result = env.get("GATHER_RESULT", "")
        self.summary = env.get("GITHUB_STEP_SUMMARY")
        self.dry_run = env.get("DRY_RUN") == "true"
        self.stub = env.get("STUB_MODELS") == "true"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _status(gh: GitHub, e: Env, state: str, description: str) -> None:
    cfg = config_mod.load()
    gh.request("POST", f"/repos/{e.repo}/statuses/{e.head}",
               {"state": state, "context": cfg["status_context"], "description": description[:STATUS_DESC],
                "target_url": e.run_url})


def _comment(gh: GitHub, e: Env, body: str) -> None:
    if e.dry_run:
        _summary(e, body)
        return
    gh.request("POST", f"/repos/{e.repo}/issues/{e.pr}/comments", {"body": body})


def _summary(e: Env, text: str) -> None:
    if e.summary:
        with open(e.summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n\n")


def already_posted(gh: GitHub, e: Env) -> bool:
    """Idempotency (I5): a review whose state marker carries this run id already exists."""
    for review in gh.paginate(f"/repos/{e.repo}/pulls/{e.pr}/reviews", limit=1000):
        if (review.get("user") or {}).get("login") == "github-actions[bot]":
            st = state_codec.decode(review.get("body") or "")
            if st and st.get("run") == e.run_id:
                return True
    return False


def post_review(gh: GitHub, e: Env, review: Review, manifest: dict) -> str:
    """One atomic create-review call. On a 422 (an anchor GitHub won't accept, S5), retry once with every
    Finding in the body. Returns how it was posted."""
    payload = {"commit_id": manifest["head_sha"], "event": "COMMENT", "body": render.review_body(review, manifest),
               "comments": render.comments(review, manifest)}
    try:
        gh.request("POST", f"/repos/{e.repo}/pulls/{e.pr}/reviews", payload)
        return "inline"
    except GitHubError as err:
        if err.status != 422 or not payload["comments"]:
            raise
    for f in review.new:
        f.inline = False
    review.notes.append("GitHub rejected an inline anchor, so every Finding is listed in this body instead.")
    payload = {"commit_id": manifest["head_sha"], "event": "COMMENT", "body": render.review_body(review, manifest),
               "comments": []}
    gh.request("POST", f"/repos/{e.repo}/pulls/{e.pr}/reviews", payload)
    return "body-only"


def reply_fixed(gh: GitHub, e: Env, review: Review, manifest: dict) -> int:
    """Reply "Fixed in Round N" once per fixed Finding that has a thread (S6: threads can't be resolved)."""
    targets = {p["id"]: p["thread"]["comment_id"] for p in review.fixed if p.get("thread")}
    if not targets:
        return 0
    done = set()
    for c in gh.paginate(f"/repos/{e.repo}/pulls/{e.pr}/comments", limit=5000):
        body = c.get("body") or ""
        if (c.get("user") or {}).get("login") == "github-actions[bot]" and body.startswith("<!-- crv:fixed:"):
            done.add(body[len("<!-- crv:fixed:"):].split(" ", 1)[0])
    n = 0
    for fid, comment_id in targets.items():
        if fid in done:
            continue
        gh.request("POST", f"/repos/{e.repo}/pulls/{e.pr}/comments/{comment_id}/replies",
                   {"body": render.fixed_reply(fid, manifest["round"], manifest["head_sha"])})
        n += 1
    return n


def stop_message(results: list[dict], manifest: dict) -> str | None:
    """A model-job failure that stops the whole run (§13), as the message to show, or None."""
    classes = {(r.get("failure") or {}).get("class") for r in results if r and r.get("status") == "failed"}
    mode = manifest["auth_mode"]
    secret = "CLAUDE_CODE_OAUTH_TOKEN" if mode == "subscription" else "ANTHROPIC_API_KEY"
    if "credential_leak" in classes:
        return ("A model job's output contained its own credential, so it was discarded and nothing is posted. "
                f"Rotate the `{secret}` secret.")
    if "credential_missing" in classes:
        return f"The `{secret}` secret is not set for this repository."
    if "credential_rejected" in classes:
        return (f"The `{secret}` secret was rejected."
                + (" Create a new token with `claude setup-token` (tokens last one year)." if mode == "subscription" else ""))
    if "model_unavailable" in classes:
        return f"The pinned model `{manifest['profile']['assess']['model']}` is not available for this credential."
    if "limit_reached" in classes:
        return ("Subscription limit reached (it is shared with your own Claude use). Wait for the reset, or re-run "
                "with the `claude-review-api` label." if mode == "subscription" else "API rate or spend limit reached.")
    return None


def usage_note(results: list[dict]) -> str | None:
    turns = sum((r.get("usage") or {}).get("turns") or 0 for r in results if r)
    costs = [(r.get("usage") or {}).get("cost_usd") for r in results if r]
    costs = [c for c in costs if isinstance(c, (int, float))]
    if not turns and not costs:
        return None
    return f"Model usage: {turns} turn(s)" + (f", about ${sum(costs):.2f} at API prices" if costs else "") + "."


def _describe(review: Review) -> str:
    blocking = sum(1 for r in review.scorecard if r["outcome"] == "blocking")
    failed = [r["name"] for r in review.scorecard if r["outcome"] == "failed"]
    text = f"{len(review.new)} new, {len(review.still_open)} open, {len(review.fixed)} fixed"
    if blocking:
        text += f"; {blocking} Aspect(s) blocking"
    if failed:
        text += f"; failed: {', '.join(failed)}"
    return text


def run(gh: GitHub, e: Env) -> str:
    stop = _load(e.context / "stop.json")
    if stop:
        _comment(gh, e, f"## Claude review · not run\n\n{stop['message']}\n\n[Run log]({e.run_url})")
        _status(gh, e, "error", "Review not run: " + stop["reason"])
        return "stopped"
    manifest = _load(e.context / "manifest.json")
    if e.gather_result != "success" or manifest is None:
        fail(gh, e, "Collecting the review context failed, so no Review was made.")
        return "failed"
    e.dry_run = e.dry_run or manifest["dry_run"]
    groups = {g["id"]: _load(e.results / f"{g['id']}.json") or {"status": "failed"} for g in manifest["groups"]}
    confirm = _load(e.confirm)
    stopped = stop_message(list(groups.values()) + [confirm or {}], manifest)
    if stopped:
        fail(gh, e, stopped, manifest)
        return "failed"
    review = build(manifest, groups, confirm)
    note = usage_note(list(groups.values()) + [confirm or {}])
    if note:
        review.notes.append(note)
    if e.stub:
        review.notes.append("Stand-in model jobs: no model ran, so these Findings are examples, not a review.")
    if review.failure:
        fail(gh, e, review.failure, manifest)
        return "failed"
    if e.dry_run:
        _summary(e, render.review_body(review, manifest))
        for c in render.comments(review, manifest):
            _summary(e, f"**Inline on `{c['path']}:{c['line']}`**\n\n{c['body']}")
        _status(gh, e, "success", "Dry run: nothing posted. " + _describe(review))
        return "dry-run"
    if already_posted(gh, e):
        how = "already-posted"
    else:
        how = post_review(gh, e, review, manifest)
    reply_fixed(gh, e, review, manifest)
    _status(gh, e, "success", _describe(review))
    return how


def fail(gh: GitHub, e: Env, message: str, manifest: dict | None = None) -> None:
    m = manifest or {"run_url": e.run_url, "round": "?", "head_sha": e.head}
    _comment(gh, e, render.failure_body(message, m))
    _status(gh, e, "error", "Review failed")


def main(argv: list[str]) -> int:
    e = Env(dict(os.environ))
    gh = GitHub(os.environ["GH_TOKEN"])
    if argv[1:] == ["--fail"]:
        fail(gh, e, "The reviewer itself failed while posting. See the run log.")
        return 0
    print(f"publish: {run(gh, e)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
