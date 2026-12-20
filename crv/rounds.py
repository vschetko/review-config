"""Read the previous Round from GitHub and decide what each earlier Finding's status is now (§9.12, I10, A4, A5).

Trusted only:
- a state marker at the end of a review by `github-actions[bot]` whose run is a run of the calling
  workflow in this repository, for this pull request;
- `/ack <reason>` replies and thread resolutions by Maintainers.
"""
from __future__ import annotations

import re

from crv import state as state_codec
from crv.github import GitHub, GitHubError

BOT_REST = "github-actions[bot]"
BOT_GRAPHQL = "github-actions"
FINDING_MARKER_RE = re.compile(r"\A<!-- crv:finding:(R[0-9]{1,3}-[0-9]{1,4}) -->")
ACK_RE = re.compile(r"\A/ack[ \t]+(\S.{0,300})")
ACK_ID_RE = re.compile(r"\A/ack[ \t]+(R[0-9]{1,3}-[0-9]{1,4})[ \t]+(\S.{0,300})")
ENTRY_KEYS = {"id": str, "aspect": str, "severity": str, "title": str, "path": str, "line": int, "excerpt": str,
              "status": str}
THREADS_QUERY = """
query($owner: String!, $name: String!, $pr: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $pr) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved
          resolvedBy { login }
          comments(first: 50) { nodes { databaseId url body author { login } } }
        }
      }
    }
  }
}"""


def _valid_entry(f) -> bool:
    return (isinstance(f, dict) and all(isinstance(f.get(k), t) and not isinstance(f.get(k), bool) for k, t in ENTRY_KEYS.items())
            and re.fullmatch(r"R[0-9]{1,3}-[0-9]{1,4}", f["id"]) is not None and f["status"] in ("open", "acknowledged")
            and f["severity"] in ("blocker", "major", "minor", "nit") and re.fullmatch(r"[a-z0-9-]{1,40}", f["aspect"])
            and f["line"] >= 1 and (f.get("key") is None or isinstance(f.get("key"), str)))


def find_state(gh: GitHub, repo: str, pr: int, workflow_path: str, run_id: int) -> tuple[dict | None, list[str]]:
    """The latest verified state, and notes about anything rejected."""
    notes: list[str] = []
    candidates = []
    for review in gh.paginate(f"/repos/{repo}/pulls/{pr}/reviews", limit=1000):
        if (review.get("user") or {}).get("login") != BOT_REST:
            continue
        st = state_codec.decode(review.get("body") or "")
        if st:
            candidates.append((review["id"], st))
    for _rid, st in sorted(candidates, key=lambda c: c[0], reverse=True):
        try:
            run = gh.request("GET", f"/repos/{repo}/actions/runs/{int(st['run'])}")
        except GitHubError:
            notes.append("A previous Round's state referenced a run that doesn't exist; it was ignored.")
            continue
        ok = (run.get("path") == workflow_path and (run.get("repository") or {}).get("full_name") == repo
              and run.get("id") != run_id and st.get("pr") == pr and isinstance(st.get("round"), int)
              and 1 <= st["round"] < 999 and isinstance(st.get("head"), str) and re.fullmatch(r"[0-9a-f]{40}", st["head"]))
        if not ok:
            notes.append("A review carried a state marker that doesn't come from this workflow; it was ignored.")
            continue
        st["findings"] = [f for f in st["findings"] if _valid_entry(f)]
        return st, _counted(notes)
    if candidates:
        notes.append("The previous Round's state could not be verified, so this Round starts fresh as Round 1.")
    return None, _counted(notes)


def _counted(notes: list[str]) -> list[str]:
    """One line per kind of note, with a count, instead of one per review."""
    out: list[str] = []
    for n in dict.fromkeys(notes):
        k = notes.count(n)
        out.append(n if k == 1 else f"{n.rstrip('.')} ({k} reviews).")
    return out


def threads(gh: GitHub, repo: str, pr: int) -> list[dict]:
    owner, name = repo.split("/")
    out, after = [], None
    for _ in range(10):   # at most 1,000 threads
        data = gh.graphql(THREADS_QUERY, {"owner": owner, "name": name, "pr": pr, "after": after})
        page = data["repository"]["pullRequest"]["reviewThreads"]
        out += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return out


def acknowledgements(thread_nodes: list[dict], issue_comments: list[dict], maintainers: set[str]) -> tuple[dict, dict]:
    """(finding id -> thread {comment_id, url}, finding id -> acknowledgement {by, how, reason})."""
    by_id: dict[str, dict] = {}
    acks: dict[str, dict] = {}
    for t in thread_nodes:
        comments = (t.get("comments") or {}).get("nodes") or []
        if not comments:
            continue
        first = comments[0]
        m = FINDING_MARKER_RE.match(first.get("body") or "")
        if not m or (first.get("author") or {}).get("login") != BOT_GRAPHQL:
            continue
        fid = m.group(1)
        by_id[fid] = {"comment_id": int(first["databaseId"]), "url": first["url"]}
        resolver = ((t.get("resolvedBy") or {}).get("login") or "").lower()
        if t.get("isResolved") and resolver in maintainers:
            acks[fid] = {"by": resolver, "how": "resolved", "reason": None}
        for c in comments[1:]:
            login = ((c.get("author") or {}).get("login") or "").lower()
            a = ACK_RE.match((c.get("body") or "").strip())
            if login in maintainers and a:
                acks[fid] = {"by": login, "how": "ack", "reason": a.group(1).splitlines()[0].strip()}
    for c in issue_comments:   # `/ack R1-3 reason` on the PR, for Findings posted in the body
        login = ((c.get("user") or {}).get("login") or "").lower()
        a = ACK_ID_RE.match((c.get("body") or "").strip())
        if login in maintainers and a:
            acks.setdefault(a.group(1), {"by": login, "how": "ack", "reason": a.group(2).splitlines()[0].strip()})
    return by_id, acks


def assessed(state: dict) -> list[str]:
    """Aspects the previous Round assessed successfully. States written before this field existed
    have none, which makes the next Round review the whole pull request."""
    value = state.get("assessed")
    if not isinstance(value, list) or len(value) > 20:
        return []
    return [a for a in value if isinstance(a, str) and re.fullmatch(r"[a-z0-9-]{1,40}", a)]


def _norm(text: str) -> str:
    return " ".join(text.split())


def previous_findings(state: dict, by_id: dict, acks: dict, changed_since: set[str] | None, read_head) -> list[dict]:
    """Manifest entries for the previous Round's open and Acknowledged Findings.

    `changed_since`: paths changed between the previous reviewed SHA and this head, or None if the
    previous commit is gone (force-push); then only the excerpt check can count as evidence (I13)."""
    out = []
    for f in state["findings"]:
        text = read_head(f["path"])
        excerpt = _norm(f["excerpt"])
        present = True if not excerpt else (text is not None and excerpt in _norm(text))
        ack = acks.get(f["id"]) if f["status"] == "open" else None
        status = "acknowledged" if f["status"] == "acknowledged" or ack else "open"
        out.append({"id": f["id"], "aspect": f["aspect"], "severity": f["severity"], "title": f["title"][:200],
                    "path": f["path"], "line": f["line"], "excerpt": f["excerpt"][:200], "status": status,
                    "was": f["status"], "key": f.get("key"), "thread": by_id.get(f["id"]),
                    "acknowledged": ack or (f.get("acknowledged") if f["status"] == "acknowledged" else None),
                    "evidence": {"file_changed": changed_since is not None and f["path"] in changed_since,
                                 "excerpt_present": present}})
        if out[-1]["acknowledged"] is not None and not isinstance(out[-1]["acknowledged"], dict):
            out[-1]["acknowledged"] = None
    return out
