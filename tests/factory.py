"""Builders for publish inputs: a valid manifest, group results and confirm output."""
import copy

SHA_BASE, SHA_MB, SHA_HEAD, SHA_PREV, SHA_REVIEWER = ("b" * 40, "c" * 40, "d" * 40, "e" * 40, "f" * 40)


def file(path, status="modified", hunks=((1, 20),), reviewable=True, language="ruby", reason=None):
    return {"path": path, "old_path": None, "status": status, "language": language, "reviewable": reviewable,
            "reason": reason, "additions": 2, "deletions": 1, "hunks": [list(h) for h in hunks]}


def manifest(**over):
    m = {
        "version": 1, "repo": "vschetko/review-sandbox", "pr": 7, "run_id": 1001,
        "run_url": "https://github.com/vschetko/review-sandbox/actions/runs/1001", "reviewer_sha": SHA_REVIEWER,
        "round": 1, "base_sha": SHA_BASE, "merge_base": SHA_MB, "head_sha": SHA_HEAD, "auth_mode": "subscription",
        "profile": {"name": "lean", "assess": {"model": "claude-opus-5-5", "effort": "medium"},
                    "confirm": {"model": "claude-sonnet-5-5", "effort": "low"}},
        "scope": {"kind": "full", "since": None}, "dry_run": False, "settings": {"nits": False, "min_severity": "nit"},
        "files": [file("app/models/user.rb", hunks=((1, 20), (40, 10))), file("app/a.rb", status="added", hunks=((1, 30),)),
                  file("db/schema.rb", reviewable=False, reason="generated"), file("old.rb", status="deleted", hunks=())],
        "groups": [{"id": "core", "aspects": ["correctness", "tests", "performance", "style"], "language": None},
                   {"id": "security", "aspects": ["security"], "language": None},
                   {"id": "docs-compliance", "aspects": ["docs-compliance"], "language": None}],
        "aspects": [{"id": a, "name": n, "triggered": t} for a, n, t in (
            ("correctness", "Correctness", True), ("tests", "Tests", True), ("performance", "Performance", True),
            ("style", "Style", True), ("security", "Security", True), ("docs-compliance", "Docs compliance", True),
            ("database-impact", "Database impact", False), ("api-compatibility", "API compatibility", False),
            ("operations", "Operations", False))],
        "docs": {"shortlist": ["docs/adr/0001-x.md"], "skipped": [], "changed": []},
        "skipped": [], "previous": None, "deterministic": [],
    }
    m.update(copy.deepcopy(over))
    return m


def cand(**over):
    c = {"aspect": "correctness", "kind": "defect", "severity": "major", "title": "Off-by-one in pagination",
         "description": "The last page is skipped.", "path": "app/models/user.rb", "line": 5, "start_line": None,
         "evidence": "page * size + 1", "failure_scenario": "21 items, size 10: page 3 is never shown.",
         "source": None, "suggestion": None}
    c.update(over)
    return c


def group(*candidates, docs=()):
    return {"status": "ok", "output": {"candidates": list(candidates), "docs_compliance": list(docs)}}


def failed_group(cls="transient"):
    return {"status": "failed", "failure": {"class": cls, "message": "x"}}


def confirm(*decisions, previous=()):
    return {"status": "ok", "output": {"decisions": list(decisions), "previous": list(previous)}}


def ok(cid, severity="major", merged_into=None, previous_id=None, verdict="confirm"):
    return {"candidate": cid, "verdict": verdict, "final_severity": severity, "merged_into": merged_into,
            "previous_id": previous_id, "reason": "checked"}


def prev_finding(fid, path="app/models/user.rb", line=5, status="open", was="open", aspect="correctness",
                 severity="major", file_changed=False, excerpt_present=True, key=None, thread=True):
    return {"id": fid, "aspect": aspect, "severity": severity, "title": f"Earlier {fid}", "path": path, "line": line,
            "excerpt": "old code", "status": status, "was": was, "key": key,
            "thread": {"comment_id": 55, "url": f"https://github.com/vschetko/review-sandbox/pull/7#discussion_r{fid[-1]}"}
            if thread else None,
            "acknowledged": {"by": "vschetko", "how": "ack", "reason": "by design"} if status == "acknowledged" else None,
            "evidence": {"file_changed": file_changed, "excerpt_present": excerpt_present}}


ASSESSED = ["correctness", "tests", "performance", "style", "security", "docs-compliance"]


def previous(*findings, round_no=1, sha=SHA_PREV, assessed=ASSESSED):
    return {"round": round_no, "run_id": 900, "reviewed_sha": sha, "assessed": list(assessed), "findings": list(findings)}
