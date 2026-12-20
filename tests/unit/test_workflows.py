"""Structural rules for the workflows (I4, I14), checked on the parsed YAML."""
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
YQ = os.environ.get("YQ") or shutil.which("yq")
SHA_PIN = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
WRITERS = {"gate", "publish"}


def load(path):
    out = subprocess.run([YQ, "-o=json", "-p=yaml", str(ROOT / path)], capture_output=True, check=True).stdout
    return json.loads(out)


def steps(wf):
    for name, job in wf["jobs"].items():
        for step in job.get("steps", []):
            yield name, step


@unittest.skipUnless(YQ or os.environ.get("CRV_REQUIRE_YQ"), "yq not installed")
class WorkflowRulesTest(unittest.TestCase):
    def setUp(self):
        self.review = load(".github/workflows/review.yml")
        self.files = [".github/workflows/review.yml", ".github/workflows/self-test.yml", "templates/caller.yml"]

    def test_least_privilege_I14(self):
        self.assertEqual(self.review["permissions"], {})
        for name, job in self.review["jobs"].items():
            perms = job["permissions"]
            writes = {k for k, v in perms.items() if v == "write"}
            if name not in WRITERS:
                self.assertEqual(writes, set(), f"{name} must be read-only")
            self.assertNotIn("id-token", perms, name)
        for name in ("assess", "confirm"):
            self.assertEqual(self.review["jobs"][name]["permissions"], {"contents": "read"})

    def test_pins_and_credentials(self):
        for path in self.files:
            wf = load(path)
            if "jobs" not in wf:
                continue
            for job_name, job in wf["jobs"].items():
                if "uses" in job:   # a reusable-workflow call: pinned in real callers, placeholder in the template
                    self.assertTrue(job["uses"].endswith("@<SHA>") or SHA_PIN.match(job["uses"]), path)
            for job_name, step in steps(wf):
                if "uses" in step:
                    self.assertRegex(step["uses"], SHA_PIN, f"{path}:{job_name} unpinned action")
                    if step["uses"].startswith("actions/checkout@"):
                        self.assertIs(step.get("with", {}).get("persist-credentials"), False, f"{path}:{job_name}")

    def test_no_expressions_in_run_blocks_I4(self):
        for path in self.files:
            for job_name, step in steps(load(path)):
                self.assertNotIn("${{", step.get("run", ""), f"{path}:{job_name}: use env instead")

    def test_reviewer_runs_its_own_pinned_code(self):
        for job_name, step in steps(self.review):
            if step.get("uses", "").startswith("actions/checkout@") and step["with"].get("path") == "reviewer":
                self.assertEqual(step["with"]["ref"], "${{ job.workflow_sha }}")
                self.assertEqual(step["with"]["repository"], "${{ job.workflow_repository }}")

    def test_caller_template_guards(self):
        caller = load("templates/caller.yml")
        cond = caller["jobs"]["review"]["if"]
        for guard in ("sender.type == 'User'", "head.repo.full_name == github.repository", "state == 'open'"):
            self.assertIn(guard, cond)
        self.assertFalse(caller["concurrency"]["cancel-in-progress"])
        self.assertEqual(caller["permissions"], {})


if __name__ == "__main__":
    unittest.main()
