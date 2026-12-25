import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from crv import config
from crv.gate import Inputs, main, run
from tests.fakegh import FakeGitHub

REPO = "vschetko/review-sandbox"
HEAD, BASE = "a" * 40, "b" * 40
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
CFG = config.load()
PR_PATH = f"/repos/{REPO}/pulls/7"
RUNS_PATH = f"/repos/{REPO}/actions/workflows/claude-review.yml/runs"


def event(**over):
    e = {"action": "labeled", "label": {"name": "claude-review"}, "repository": {"full_name": REPO},
         "sender": {"login": "vschetko", "type": "User"}, "pull_request": {"number": 7}}
    e.update(over)
    return e


def pr(**over):
    p = {"number": 7, "state": "open", "head": {"sha": HEAD, "repo": {"full_name": REPO}}, "base": {"sha": BASE},
         "labels": [{"name": "claude-review"}, {"name": "bug"}]}
    p.update(over)
    return p


def inputs(**over):
    i = dict(repo=REPO, run_id=500, run_url=f"https://github.com/{REPO}/actions/runs/500",
             workflow_ref=f"{REPO}/.github/workflows/claude-review.yml@refs/pull/7/merge", auth_mode="subscription",
             has_oauth_token=True, has_api_key=False)
    i.update(over)
    return Inputs(**i)


def runs(n_pr, n_other=0, extra=()):
    items = [{"id": 100 + i, "conclusion": "success", "created_at": "2026-12-21T0%d:00:00Z" % (i % 10),
              "pull_requests": [{"number": 7}], "head_sha": HEAD} for i in range(n_pr)]
    items += [{"id": 300 + i, "conclusion": "success", "created_at": "2026-12-21T09:00:00Z",
               "pull_requests": [{"number": 8}], "head_sha": "c" * 40} for i in range(n_other)]
    return [{"workflow_runs": items + list(extra)}]


def fake(pr_payload=None, run_pages=None, files=None):
    f = FakeGitHub()
    f.on("GET", PR_PATH, pr_payload or pr())
    f.on("GET", RUNS_PATH, pages=run_pages or runs(0))
    f.on("GET", PR_PATH + "/files", pages=[files if files is not None else [{"filename": "a.rb", "changes": 10}]])
    for name in ("claude-review", "claude-review-api"):
        f.on("DELETE", f"/repos/{REPO}/issues/7/labels/{name}", [], status=200)
    f.on("POST", f"/repos/{REPO}/issues/7/comments", {"id": 1}, status=201)
    f.on("POST", f"/repos/{REPO}/statuses/{HEAD}", {"id": 1}, status=201)
    return f


def go(f, e=None, i=None):
    return run(f.client(), e or event(), i or inputs(), CFG, NOW)


class QuietChecksTest(unittest.TestCase):
    """Strangers, bots, forks, closed PRs and duplicates: no side effects at all (I1, I5, A6)."""

    def assert_quiet(self, g, f, reason):
        self.assertFalse(g.proceed)
        self.assertEqual(g.reason, reason)
        self.assertEqual([c for c in f.calls if c[0] != "GET"], [])

    def test_event_checks(self):
        cases = {
            "not-a-review-label": event(label={"name": "bug"}),
            "wrong-repository": event(repository={"full_name": "evil/fork"}),
            "sender-not-a-user": event(sender={"login": "dependabot[bot]", "type": "Bot"}),
            "sender-not-a-maintainer": event(sender={"login": "stranger", "type": "User"}),
        }
        for reason, e in cases.items():
            f = fake()
            self.assert_quiet(go(f, e), f, reason)
            self.assertEqual(f.calls, [])
        f = fake()
        self.assert_quiet(go(f, event(action="unlabeled")), f, "not-a-review-label")

    def test_maintainer_match_is_case_insensitive(self):
        self.assertTrue(go(fake(), event(sender={"login": "VSchetko", "type": "User"})).proceed)

    def test_pr_checks(self):
        cases = {
            "pr-not-open": pr(state="closed"),
            "pr-from-fork": pr(head={"sha": HEAD, "repo": {"full_name": "evil/review-sandbox"}}),
            "duplicate-run": pr(labels=[{"name": "bug"}]),
        }
        for reason, p in cases.items():
            f = fake(pr_payload=p)
            self.assert_quiet(go(f), f, reason)


class VisibleStopsTest(unittest.TestCase):
    def test_bad_sha_comments_without_repeating_it(self):
        for bad in ("$(touch pwn)", "a" * 39, "a" * 41, "a" * 63, "a" * 65, "A" * 40, HEAD + "\n", None):
            for side in ("head", "base"):
                f = fake(pr_payload=pr(**{side: {"sha": bad, "repo": {"full_name": REPO}}}))
                g = go(f)
                self.assertEqual(g.outputs(), {"proceed": "false", "reason": "bad-sha"})
                body = f.made("POST", f"/repos/{REPO}/issues/7/comments")[0][2]["body"]
                self.assertIn("commit ID", body)
                self.assertNotIn(str(bad), body)
                self.assertTrue(f.made("DELETE"))                          # so the label can be added again
                self.assertEqual(f.made("POST", f"/repos/{REPO}/statuses"), [])

    def test_bad_sha_fails_the_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            event_path, out = Path(tmp, "event.json"), Path(tmp, "out")
            event_path.write_text(json.dumps(event()))
            env = {"GITHUB_EVENT_PATH": str(event_path), "GITHUB_OUTPUT": str(out), "GH_TOKEN": "t", "GITHUB_REPOSITORY": REPO,
                   "GITHUB_RUN_ID": "500", "GITHUB_WORKFLOW_REF": inputs().workflow_ref, "AUTH_MODE": "subscription",
                   "HAS_OAUTH_TOKEN": "true"}
            f = fake(pr_payload=pr(head={"sha": "x", "repo": {"full_name": REPO}}))
            with mock.patch.dict(os.environ, env), mock.patch("crv.gate.GitHub", lambda _t: f.client()), \
                    contextlib.redirect_stdout(io.StringIO()) as log:
                self.assertEqual(main(), 1)
            self.assertIn("::error::", log.getvalue())
            self.assertIn("proceed=false\n", out.read_text())

    def test_missing_secret_comments_and_errors(self):
        f = fake()
        g = go(f, i=inputs(has_oauth_token=False))
        self.assertEqual((g.proceed, g.reason), (False, "auth-config"))
        body = f.made("POST", f"/repos/{REPO}/issues/7/comments")[0][2]["body"]
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", body)
        self.assertEqual(f.made("POST", "/repos/vschetko/review-sandbox/statuses")[0][2]["state"], "error")

    def test_api_label_forces_api_mode(self):
        f = fake(pr_payload=pr(labels=[{"name": "claude-review-api"}]))
        g = go(f, e=event(label={"name": "claude-review-api"}), i=inputs(has_api_key=True))
        self.assertEqual((g.proceed, g.auth_mode), (True, "api"))
        f = fake(pr_payload=pr(labels=[{"name": "claude-review-api"}]))
        g = go(f, e=event(label={"name": "claude-review-api"}))
        self.assertEqual(g.reason, "auth-config")
        self.assertIn("ANTHROPIC_API_KEY", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])

    def test_bad_auth_variable(self):
        f = fake()
        self.assertEqual(go(f, i=inputs(auth_mode="free")).reason, "auth-config")
        self.assertIn("CLAUDE_REVIEW_AUTH", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])

    def test_stub_models_need_no_credential(self):
        self.assertTrue(go(fake(), i=inputs(has_oauth_token=False, stub_models=True)).proceed)
        self.assertEqual(go(fake(), i=inputs(has_oauth_token=False)).reason, "auth-config")

    def test_stand_in_runs_are_exempt_from_rate_limits(self):
        f = fake(run_pages=runs(3, n_other=50))
        self.assertTrue(go(f, i=inputs(stub_models=True)).proceed)
        self.assertEqual(f.made("GET", RUNS_PATH), [])                 # not even counted
        self.assertEqual(go(fake(run_pages=runs(3)), i=inputs()).reason, "rate-limited")
        f = fake(files=[{"filename": "a.rb", "changes": 1501}])         # the size limit still applies
        self.assertEqual(go(f, i=inputs(stub_models=True)).reason, "too-large")

    def test_rate_limit_per_pr(self):
        f = fake(run_pages=runs(3))
        g = go(f)
        self.assertEqual(g.reason, "rate-limited")
        body = f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"]
        self.assertIn("3 Reviews in the last 24 hours (limit 3)", body)
        self.assertIn("allowed after 2026-12-22 00:00 UTC", body)
        self.assertEqual(f.made("POST", "/repos/vschetko/review-sandbox/statuses"), [])
        self.assertTrue(f.made("DELETE"))

    def test_rate_limit_ignores_skipped_cancelled_old_and_self(self):
        extra = [{"id": 500, "conclusion": None, "created_at": "2026-12-21T11:00:00Z", "pull_requests": [{"number": 7}]},
                 {"id": 600, "conclusion": "skipped", "created_at": "2026-12-21T11:00:00Z", "pull_requests": [{"number": 7}]},
                 {"id": 601, "conclusion": "cancelled", "created_at": "2026-12-21T11:00:00Z", "pull_requests": [{"number": 7}]},
                 {"id": 602, "conclusion": "success", "created_at": "2026-12-20T11:00:00Z", "pull_requests": [{"number": 7}]}]
        f = fake(run_pages=runs(2, extra=extra))
        self.assertTrue(go(f).proceed)
        query = f.made("GET", RUNS_PATH)[0][3]
        self.assertEqual(query["created"], ">=2026-12-20T12:00:00Z")

    def test_rate_limit_per_repo(self):
        f = fake(run_pages=runs(0, n_other=5))
        g = go(f)
        self.assertEqual(g.reason, "rate-limited")
        self.assertIn("this repository has had 5", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])

    def test_api_mode_uses_the_full_profile_limits(self):
        api = inputs(has_api_key=True)
        e = event(label={"name": "claude-review-api"})
        p = pr(labels=[{"name": "claude-review-api"}])
        self.assertTrue(go(fake(p, run_pages=runs(3, n_other=5)), e=e, i=api).proceed)
        self.assertEqual(go(fake(p, run_pages=runs(10)), e=e, i=api).reason, "rate-limited")
        self.assertTrue(go(fake(p, files=[{"filename": "a.rb", "changes": 5000}]), e=e, i=api).proceed)

    def test_size_limits_exclude_lockfiles(self):
        f = fake(files=[{"filename": "Gemfile.lock", "changes": 50000}, {"filename": "a.rb", "changes": 100}])
        self.assertTrue(go(f).proceed)
        f = fake(files=[{"filename": "a.rb", "changes": 1501}])
        self.assertEqual(go(f).reason, "too-large")
        self.assertIn("`claude-review-api` label", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])
        big = copy.deepcopy(CFG)
        big["profiles"]["lean"]["limits"]["max_files"] = 2
        f = fake(files=[{"filename": f"{i}.rb", "changes": 1} for i in range(3)])
        self.assertEqual(run(f.client(), event(), inputs(), big, NOW).reason, "too-large")


class ClaimTest(unittest.TestCase):
    def test_sha256_repository(self):
        head, base = "a" * 64, "b" * 64
        f = fake(pr_payload=pr(head={"sha": head, "repo": {"full_name": REPO}}, base={"sha": base}))
        f.on("POST", f"/repos/{REPO}/statuses/{head}", {"id": 1}, status=201)
        g = go(f)
        self.assertTrue(g.proceed)
        self.assertEqual((g.outputs()["head_sha"], g.outputs()["base_sha"]), (head, base))

    def test_proceeds_removes_labels_sets_pending(self):
        f = fake()
        g = go(f)
        self.assertTrue(g.proceed)
        self.assertEqual(g.outputs(), {"proceed": "true", "reason": "ok", "pr": "7", "head_sha": HEAD,
                                       "base_sha": BASE, "auth_mode": "subscription"})
        deleted = sorted(c[1].rsplit("/", 1)[1] for c in f.made("DELETE"))
        self.assertEqual(deleted, ["claude-review", "claude-review-api"])
        status = f.made("POST", "/repos/vschetko/review-sandbox/statuses")[0][2]
        self.assertEqual((status["state"], status["context"]), ("pending", "claude-review"))
        self.assertEqual(f.made("POST", f"/repos/{REPO}/issues"), [])
        order = [c[0] for c in f.calls]
        self.assertLess(order.index("DELETE"), order.index("POST"))   # labels first, then status

    def test_quiet_outputs_have_no_ids(self):
        self.assertEqual(go(fake(), event(sender={"login": "x", "type": "User"})).outputs(),
                         {"proceed": "false", "reason": "sender-not-a-maintainer"})


if __name__ == "__main__":
    unittest.main()
