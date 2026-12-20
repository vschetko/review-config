import json
import shutil
import tempfile
import unittest
from pathlib import Path

from crv import state as state_codec, stub
from crv.publish import Env, run
from crv.review import build
from tests.factory import SHA_HEAD, cand, confirm, group, manifest, ok, prev_finding, previous
from tests.fakegh import FakeGitHub

REPO = "vschetko/review-sandbox"
REVIEWS = f"/repos/{REPO}/pulls/7/reviews"
STATUS = f"/repos/{REPO}/statuses/{SHA_HEAD}"


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.summary = self.tmp / "summary.md"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def env(self, **over):
        e = {"GITHUB_REPOSITORY": REPO, "PR": "7", "HEAD_SHA": SHA_HEAD, "GITHUB_RUN_ID": "1001",
             "CONTEXT_DIR": str(self.tmp / "context"), "RESULTS_DIR": str(self.tmp / "results"),
             "CONFIRM_FILE": str(self.tmp / "confirm.json"), "GATHER_RESULT": "success",
             "GITHUB_STEP_SUMMARY": str(self.summary), "DRY_RUN": "false"}
        e.update(over)
        return Env(e)

    def write(self, m=None, groups=None, conf=None, stop=None):
        ctx = self.tmp / "context"
        ctx.mkdir(exist_ok=True)
        if stop:
            (ctx / "stop.json").write_text(json.dumps(stop))
        if m:
            (ctx / "manifest.json").write_text(json.dumps(m))
        (self.tmp / "results").mkdir(exist_ok=True)
        for gid, res in (groups or {}).items():
            (self.tmp / "results" / f"{gid}.json").write_text(json.dumps(res))
        if conf:
            (self.tmp / "confirm.json").write_text(json.dumps(conf))

    def fake(self, reviews_status=200, existing=()):
        f = FakeGitHub()
        f.on("GET", REVIEWS, pages=[list(existing)])
        f.on("POST", REVIEWS, {"id": 9}, status=reviews_status)
        f.on("POST", STATUS, {"id": 1}, status=201)
        f.on("POST", f"/repos/{REPO}/issues/7/comments", {"id": 2}, status=201)
        f.on("GET", f"/repos/{REPO}/pulls/7/comments", pages=[[]])
        f.on("POST", f"/repos/{REPO}/pulls/7/comments/55/replies", {"id": 3}, status=201)
        return f

    def standard(self):
        g = {"core": group(cand()), "security": group(), "docs-compliance": group()}
        self.write(manifest(), g, confirm(ok("core:1")))

    def test_posts_one_review_and_success(self):
        self.standard()
        f = self.fake()
        self.assertEqual(run(f.client(), self.env()), "inline")
        posted = f.made("POST", REVIEWS)
        self.assertEqual(len(posted), 1)
        body = posted[0][2]
        self.assertEqual((body["commit_id"], body["event"], len(body["comments"])), (SHA_HEAD, "COMMENT", 1))
        self.assertEqual(state_codec.decode(body["body"])["run"], 1001)
        self.assertEqual(f.made("POST", STATUS)[-1][2]["state"], "success")

    def test_422_falls_back_to_body_only(self):
        self.standard()
        f = self.fake(reviews_status=[422, 200])
        self.assertEqual(run(f.client(), self.env()), "body-only")
        second = f.made("POST", REVIEWS)[1][2]
        self.assertEqual(second["comments"], [])
        self.assertIn("GitHub rejected an inline anchor", second["body"])
        self.assertIn("Findings outside the diff", second["body"])

    def test_rerun_does_not_post_twice_I5(self):
        self.standard()
        existing = [{"id": 5, "user": {"login": "github-actions[bot]"},
                     "body": state_codec.encode({"v": 1, "run": 1001, "round": 1, "pr": 7, "head": SHA_HEAD, "findings": []})}]
        f = self.fake(existing=existing)
        self.assertEqual(run(f.client(), self.env()), "already-posted")
        self.assertEqual(f.made("POST", REVIEWS), [])
        self.assertEqual(f.made("POST", STATUS)[-1][2]["state"], "success")

    def test_stop_and_gather_failure_are_visible_I11(self):
        self.write(stop={"reason": "too-large", "message": "Too large."})
        f = self.fake()
        self.assertEqual(run(f.client(), self.env()), "stopped")
        self.assertIn("Too large.", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])
        self.assertEqual(f.made("POST", STATUS)[0][2]["state"], "error")
        shutil.rmtree(self.tmp / "context")
        f = self.fake()
        self.assertEqual(run(f.client(), self.env(GATHER_RESULT="failure")), "failed")
        self.assertIn("failed", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])
        self.assertEqual(f.made("POST", STATUS)[0][2]["state"], "error")

    def test_confirm_failure_posts_no_findings(self):
        self.write(manifest(), {"core": group(cand()), "security": group(), "docs-compliance": group()}, None)
        f = self.fake()
        self.assertEqual(run(f.client(), self.env()), "failed")
        self.assertEqual(f.made("POST", REVIEWS), [])

    def test_subscription_limit_stops_the_run(self):
        limit = {"status": "failed", "failure": {"class": "limit_reached", "detail": ""}}
        self.write(manifest(), {"core": group(cand()), "security": limit, "docs-compliance": group()}, confirm(ok("core:1")))
        f = self.fake()
        self.assertEqual(run(f.client(), self.env()), "failed")
        self.assertEqual(f.made("POST", REVIEWS), [])
        self.assertIn("Subscription limit reached", f.made("POST", f"/repos/{REPO}/issues")[0][2]["body"])
        self.assertEqual(f.made("POST", STATUS)[-1][2]["state"], "error")

    def test_dry_run_posts_nothing(self):
        self.standard()
        f = self.fake()
        self.assertEqual(run(f.client(), self.env(DRY_RUN="true")), "dry-run")
        self.assertEqual([c for c in f.calls if c[0] == "POST" and c[1] != STATUS], [])
        self.assertIn("Claude review · Round 1", self.summary.read_text())
        self.assertIn("Inline on", self.summary.read_text())

    def test_fixed_replies_once(self):
        prev = previous(prev_finding("R1-1", file_changed=True))
        self.write(manifest(round=2, previous=prev), {"core": group(), "security": group(), "docs-compliance": group()},
                   confirm(previous=[{"id": "R1-1", "status": "fixed", "reason": "x"}]))
        f = self.fake()
        run(f.client(), self.env())
        replies = f.made("POST", f"/repos/{REPO}/pulls/7/comments/55/replies")
        self.assertEqual(len(replies), 1)
        self.assertTrue(replies[0][2]["body"].startswith("<!-- crv:fixed:R1-1 -->"))
        f = self.fake()
        f.on("GET", f"/repos/{REPO}/pulls/7/comments", pages=[[{"user": {"login": "github-actions[bot]"},
                                                               "body": replies[0][2]["body"]}]])
        run(f.client(), self.env())
        self.assertEqual(f.made("POST", f"/repos/{REPO}/pulls/7/comments/55/replies"), [])


class StubTest(unittest.TestCase):
    def test_stub_output_flows_through_build(self):
        m = manifest()
        results = {g["id"]: stub.assess(m, g["id"], set()) for g in m["groups"]}
        c = stub.confirm(m, results, set())
        r = build(m, results, c)
        self.assertEqual(len(r.new), 3)
        self.assertTrue(all(f.title.startswith("[stub]") for f in r.new))
        failed = stub.assess(m, "security", {"security"})
        r = build(m, {**results, "security": failed}, c)
        self.assertEqual(next(x["outcome"] for x in r.scorecard if x["id"] == "security"), "failed")
        self.assertEqual(stub.confirm(m, results, {"confirm"})["status"], "failed")

    def test_stub_maps_onto_acknowledged_so_build_drops_it(self):
        m = manifest(round=2, previous=previous(prev_finding("R1-1", status="acknowledged")))
        m["previous"]["findings"][0]["title"] = "[stub] Example Finding from the core group"
        results = {g["id"]: stub.assess(m, g["id"], set()) for g in m["groups"]}
        r = build(m, results, stub.confirm(m, results, set()))
        self.assertEqual((len(r.new), r.dropped["acknowledged"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
