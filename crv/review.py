"""Decide the review: validate, confirm, clamp, carry Rounds forward, assign IDs, anchor, score.

`build()` is a pure function of gather's manifest, the Aspect groups' results and the confirm job's
decisions. Everything the model said is re-checked here (I6, I9, I13); nothing it said is trusted to
be in range, consistent or honest. Rendering to markdown lives in `crv.render`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from crv.aspects import ASPECTS, RANK, cap, lower
from crv.schema import Schema
from crv.secrets import scan

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"
MANIFEST_SCHEMA = Schema.load(SCHEMA_DIR / "context-manifest.schema.json")
CANDIDATES_SCHEMA = Schema.load(SCHEMA_DIR / "candidates.schema.json")
CONFIRMED_SCHEMA = Schema.load(SCHEMA_DIR / "confirmed.schema.json")

MAX_INLINE = 30
MAX_NEW = 50      # new Findings per Round; the rest are counted, not posted
LIMITS = {"title": 120, "description": 2000, "evidence": 1500, "failure_scenario": 1000, "suggestion": 4000}
SUGGESTION_LINES = 40
DOC_KINDS = {"doc-mismatch", "missing", "doc-conflict"}
TEXT_FIELDS = ("title", "description", "evidence", "failure_scenario", "suggestion")


class ManifestError(Exception):
    """gather produced an invalid manifest: a bug in this pipeline, never the model's fault."""


@dataclass
class Finding:
    aspect: str
    kind: str
    severity: str
    title: str
    description: str
    path: str
    line: int
    evidence: str
    start_line: int | None = None
    failure_scenario: str | None = None
    source: dict | None = None
    suggestion: str | None = None
    key: str | None = None            # set for deterministic Findings
    id: str | None = None
    inline: bool = False
    withheld: list[str] = field(default_factory=list)   # fields removed by the secret scan


@dataclass
class Review:
    failure: str | None = None                  # set: post a failure comment only
    new: list[Finding] = field(default_factory=list)
    still_open: list[dict] = field(default_factory=list)
    fixed: list[dict] = field(default_factory=list)
    newly_acknowledged: list[dict] = field(default_factory=list)
    scorecard: list[dict] = field(default_factory=list)
    docs_compliance: list[dict] = field(default_factory=list)
    dropped: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    nothing_to_review: bool = False

    @property
    def inline(self) -> list[Finding]:
        return [f for f in self.new if f.inline]

    @property
    def outside(self) -> list[Finding]:
        return [f for f in self.new if not f.inline]


def _truncate(text: str | None, limit: int) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _anchorable(file: dict, line: int, start_line: int | None) -> bool:
    if file["status"] == "deleted":
        return False
    for start, count in file["hunks"]:
        end = start + count - 1
        if start <= line <= end:
            return start_line is None or start <= start_line <= line
    return False


def _check_candidate(c: dict, aspects: list[str], files: dict) -> str | None:
    """Return why the Candidate is invalid, or None."""
    f = files.get(c["path"])
    if c["aspect"] not in aspects:
        return "aspect not assessed by this group"
    if f is None or not f["reviewable"]:
        return "path is not a reviewable changed file"
    if c["line"] < 1 or (c["start_line"] is not None and not 1 <= c["start_line"] <= c["line"]):
        return "bad line range"
    if not c["title"].strip() or not c["evidence"].strip() or not c["description"].strip():
        return "empty title, description or evidence"
    if RANK[c["severity"]] <= RANK["major"] and not (c["failure_scenario"] or "").strip():
        return "major or blocker without a failure scenario"
    if c["kind"] in DOC_KINDS and not c["source"]:
        return "Doc Finding without a source"
    return None


def _clean(c: dict) -> dict:
    out = dict(c)
    for name, limit in LIMITS.items():
        out[name] = _truncate(out.get(name), limit)
    if out.get("suggestion") is not None and out["suggestion"].count("\n") >= SUGGESTION_LINES:
        out["suggestion"] = None
    return out


def _scan_fields(f: Finding) -> None:
    """Withhold any field that looks like it holds a secret (I8). The value is never logged."""
    for name in TEXT_FIELDS:
        value = getattr(f, name)
        if value and scan(value):
            f.withheld.append(name)
            setattr(f, name, None if name in ("failure_scenario", "suggestion") else "[withheld by the secret scan]")
    if f.source and any(scan(str(v)) for v in f.source.values() if v):
        f.withheld.append("source")
        f.source = None


def _sort_key(f: Finding):
    order = list(ASPECTS)
    return (RANK[f.severity], order.index(f.aspect) if f.aspect in order else len(order), f.aspect, f.path, f.line)


def build(manifest: dict, groups: dict[str, dict], confirm: dict | None) -> Review:
    errors = MANIFEST_SCHEMA.errors(manifest)
    if errors:
        raise ManifestError("; ".join(errors[:5]))
    review = Review(dropped={"unconfirmed": 0, "invalid": 0, "merged": 0, "acknowledged": 0, "nit": 0,
                             "fixed_without_evidence": 0, "below_threshold": 0})
    files = {f["path"]: f for f in manifest["files"]}
    nits = manifest["settings"]["nits"]
    min_severity = manifest["settings"]["min_severity"]
    previous = {p["id"]: p for p in (manifest["previous"] or {}).get("findings", [])}
    round_no = manifest["round"]

    no_change = manifest["scope"]["kind"] == "none"
    if not manifest["groups"] and not no_change:
        review.nothing_to_review = True

    # 1. Group results: a group whose output is missing or invalid counts as failed (I7).
    failed: set[str] = set()
    candidates: dict[str, dict] = {}
    group_aspects = {g["id"]: g["aspects"] for g in manifest["groups"]}
    for gid, aspects in group_aspects.items():
        result = groups.get(gid)
        if not result or result.get("status") != "ok" or CANDIDATES_SCHEMA.errors(result.get("output")):
            failed.add(gid)
            continue
        for n, c in enumerate(result["output"]["candidates"], 1):
            if _check_candidate(c, aspects, files):
                review.dropped["invalid"] += 1
                continue
            candidates[f"{gid}:{n}"] = _clean(c)
        if "docs-compliance" in aspects:
            for row in result["output"]["docs_compliance"]:
                if scan(row["doc"]) or scan(row["note"]):
                    row = {**row, "doc": "[withheld]" if scan(row["doc"]) else row["doc"], "note": "[withheld by the secret scan]"}
                review.docs_compliance.append(row)

    if group_aspects and len(failed) == len(group_aspects):
        review.failure = "Every Aspect group failed, so there are no Findings to report."
        return review
    if (candidates or previous) and not no_change:
        if confirm is None or confirm.get("status") != "ok" or CONFIRMED_SCHEMA.errors(confirm.get("output")):
            review.failure = "The confirm job failed, so no Findings are posted (unconfirmed Findings are never shown)."
            return review
    decisions_out = (confirm or {}).get("output") or {"decisions": [], "previous": []}

    # 2. Confirm decisions. A Candidate without exactly one decision is dropped.
    decided: dict[str, list[dict]] = {}
    for d in decisions_out["decisions"]:
        decided.setdefault(d["candidate"], []).append(d)
    confirmed = {cid for cid, ds in decided.items() if cid in candidates and len(ds) == 1 and ds[0]["verdict"] == "confirm"}
    mapped: dict[str, Finding] = {}   # previous id -> the Finding that re-raised it
    for cid, c in candidates.items():
        ds = decided.get(cid, [])
        if cid not in confirmed:
            review.dropped["unconfirmed"] += 1
            continue
        d = ds[0]
        target = d["merged_into"]
        if target and target != cid and target in confirmed and not decided[target][0]["merged_into"]:
            review.dropped["merged"] += 1
            continue
        severity = cap(c["aspect"], lower(d["final_severity"], c["severity"]))
        if RANK[severity] > RANK[min_severity]:
            review.dropped["below_threshold"] += 1
            continue
        if severity == "nit" and not nits:
            review.dropped["nit"] += 1
            continue
        f = Finding(**{k: c[k] for k in ("aspect", "kind", "title", "description", "path", "line", "evidence",
                                          "start_line", "failure_scenario", "source", "suggestion")}, severity=severity)
        prev = previous.get(d["previous_id"] or "")
        if prev and prev["status"] == "acknowledged":
            review.dropped["acknowledged"] += 1
            continue
        if prev:
            if prev["id"] in mapped:
                review.dropped["merged"] += 1
                continue
            mapped[prev["id"]] = f
            continue
        review.new.append(f)

    # 3. Deterministic Findings (gather's checks) are confirmed by construction.
    by_key = {p["key"]: p for p in previous.values() if p["key"]}
    seen_keys = set()
    for d in manifest["deterministic"]:
        seen_keys.add(d["key"])
        f = Finding(aspect=d["aspect"], kind=d["kind"], severity=cap(d["aspect"], d["severity"]), title=d["title"],
                    description=d["description"], path=d["path"], line=d["line"], evidence=d["evidence"], key=d["key"])
        prev = by_key.get(d["key"])
        if prev and prev["status"] == "acknowledged":
            review.dropped["acknowledged"] += 1
        elif prev:
            mapped.setdefault(prev["id"], f)
        else:
            review.new.append(f)

    # 4. Previous Findings: acknowledged, re-raised, fixed (only with evidence, I13) or still open.
    verdicts: dict[str, list[str]] = {}
    for p in decisions_out["previous"]:
        verdicts.setdefault(p["id"], []).append(p["status"])
    for pid, p in previous.items():
        if p["status"] == "acknowledged":
            if p["was"] == "open":
                review.newly_acknowledged.append(p)
            continue
        if pid in mapped:
            f = mapped[pid]
            review.still_open.append({**p, "severity": f.severity, "path": f.path, "line": f.line, "excerpt": f.evidence})
            continue
        if p["key"]:
            gone = p["key"] not in seen_keys
            (review.fixed if gone else review.still_open).append(p)
            continue
        says_fixed = verdicts.get(pid) == ["fixed"]
        evidence = p["evidence"]["file_changed"] or not p["evidence"]["excerpt_present"]
        if says_fixed and evidence:
            review.fixed.append(p)
        else:
            if says_fixed:
                review.dropped["fixed_without_evidence"] += 1
            review.still_open.append(p)

    # 4b. Docs compliance rows agree with confirmed Findings, whatever the model wrote in the table.
    review.docs_compliance = reconcile_docs(review.docs_compliance, review.new + list(mapped.values()))

    # 5. Secret scan, IDs, anchors.
    for f in review.new:
        _scan_fields(f)
    review.new.sort(key=_sort_key)
    if len(review.new) > MAX_NEW:
        review.dropped["over_limit"] = len(review.new) - MAX_NEW
        review.notes.append(f"Only the {MAX_NEW} most severe new Findings are reported in one Round.")
        review.new = review.new[:MAX_NEW]
    for n, f in enumerate(review.new, 1):
        f.id = f"R{round_no}-{n}"
    inline_count = 0
    for f in review.new:
        if inline_count < MAX_INLINE and f.path in files and _anchorable(files[f.path], f.line, f.start_line):
            f.inline = True
            inline_count += 1
        if f.start_line == f.line:
            f.start_line = None
    if len([f for f in review.new if f.path in files and _anchorable(files[f.path], f.line, f.start_line)]) > MAX_INLINE:
        review.notes.append(f"Only the {MAX_INLINE} most severe Findings are inline; the rest are listed below.")
    withheld = sum(len(f.withheld) for f in review.new)
    if withheld:
        review.notes.append(f"{withheld} field(s) withheld because they looked like secrets.")

    # 6. Scorecard (I7): built from job results, never from the model.
    review.scorecard = _scorecard(manifest, failed, review)
    carried = set((manifest["previous"] or {}).get("assessed", [])) if no_change else set()
    if no_change:
        review.notes.append(f"No reviewable changes since Round {round_no - 1}: no model ran, and earlier Findings "
                            "keep their status unless a Maintainer acknowledged them.")
    review.notes += manifest["skipped"]

    # 7. State for the next Round: open and acknowledged Findings only.
    review.state = {
        "v": 1, "run": manifest["run_id"], "round": round_no, "pr": manifest["pr"], "head": manifest["head_sha"],
        "assessed": sorted({r["id"] for r in review.scorecard if r["outcome"] not in ("failed", "not triggered")}
                           | (carried & {r["id"] for r in review.scorecard if r["outcome"] != "not triggered"})),
        "findings": [_state_entry(f.__dict__, f.id, "open") for f in review.new]
        + [_state_entry(p, p["id"], "open") for p in review.still_open]
        + [_state_entry(p, p["id"], "acknowledged") for p in previous.values() if p["status"] == "acknowledged"],
    }
    return review


KIND_STATUS = {"doc-mismatch": "mismatch", "missing": "missing", "doc-conflict": "conflict"}
PROBLEM_STATUSES = set(KIND_STATUS.values())


def doc_key(ref: str) -> str:
    """A Doc path as the model may write it (`./x`, `/w/head/x`, `/w/context/docs/x`) -> `x`."""
    ref = ref.strip()
    for prefix in ("/w/context/docs-base/", "/w/context/docs/", "/w/head/", "/w/base/", "./"):
        if ref.startswith(prefix):
            ref = ref[len(prefix):]
    return ref


def reconcile_docs(rows: list[dict], findings: list[Finding]) -> list[dict]:
    """A row may claim a problem only if a confirmed Finding of that kind cites the Doc; such a row
    without one becomes `unconfirmed`. A row that says it complies while a confirmed Doc Finding cites
    the Doc takes the Finding's status."""
    cited: dict[str, set[str]] = {}
    for f in findings:
        if f.kind in KIND_STATUS and f.source and f.source.get("kind") == "doc" and f.source.get("ref"):
            cited.setdefault(doc_key(f.source["ref"]), set()).add(KIND_STATUS[f.kind])
    out = []
    for row in rows:
        statuses = cited.get(doc_key(row["doc"]), set())
        status = row["status"]
        if status in PROBLEM_STATUSES and status not in statuses:
            status = sorted(statuses)[0] if statuses else "unconfirmed"
        elif status not in PROBLEM_STATUSES and statuses:
            status = sorted(statuses)[0]
        out.append({**row, "status": status})
    return out


def _state_entry(f: dict, fid: str, status: str) -> dict:
    excerpt = (f["excerpt"] if "excerpt" in f else f.get("evidence")) or ""
    return {"id": fid, "aspect": f["aspect"], "severity": f["severity"], "title": f["title"][:120], "path": f["path"],
            "line": f["line"], "excerpt": excerpt[:200], "status": status, "key": f.get("key")}


def _scorecard(manifest: dict, failed: set[str], review: Review) -> list[dict]:
    rows = []
    groups_of: dict[str, list[str]] = {}
    for g in manifest["groups"]:
        for a in g["aspects"]:
            groups_of.setdefault(a, []).append(g["id"])
    if manifest["scope"]["kind"] == "none":
        # No model ran: an Aspect counts as assessed only if the previous Round assessed it (I7).
        for a in (manifest["previous"] or {}).get("assessed", []):
            groups_of.setdefault(a, ["(previous Round)"])
    active = [(f.aspect, f.severity) for f in review.new] + [(p["aspect"], p["severity"]) for p in review.still_open]
    for a in manifest["aspects"]:
        counts = {s: sum(1 for asp, sev in active if asp == a["id"] and sev == s) for s in RANK}
        if not a["triggered"]:
            outcome = "not triggered"
        elif not groups_of.get(a["id"]) or any(g in failed for g in groups_of[a["id"]]):
            outcome = "failed"
        elif counts["blocker"] or counts["major"]:
            outcome = "blocking"
        elif counts["minor"] or counts["nit"]:
            outcome = "minor only"
        elif a["id"] == "docs-compliance" and not manifest["docs"]["shortlist"]:
            outcome = "no relevant Docs"
        else:
            outcome = "clean"
        rows.append({"id": a["id"], "name": a["name"], "outcome": outcome, "counts": counts})
    return rows
