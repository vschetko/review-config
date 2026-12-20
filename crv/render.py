"""Render a decided `Review` to the exact GitHub payloads. Deterministic: same input, same bytes.

Model text passes through `crv.sanitize` here and nowhere else. Everything else in the output is
this module's own template. The body never exceeds `BODY_LIMIT` (I16): sections are shortened in a
fixed order, and the Scorecard, footer and state marker are always kept.
"""
from __future__ import annotations

from crv import state as state_codec
from crv.review import Finding, Review
from crv.sanitize import cell, code, code_block, inline

BODY_LIMIT = 60_000
ICON = {"blocker": "🔴", "major": "🟠", "minor": "🟡", "nit": "⚪"}
OUTCOME = {"clean": "✅ clean", "minor only": "🟡 minor only", "blocking": "🔴 blocking", "not triggered": "➖ not triggered",
           "no relevant Docs": "➖ no relevant Docs", "failed": "⚠️ failed"}
DOC_STATUS = {"complies": "✅ complies", "mismatch": "🟠 Doc mismatch", "missing": "🟠 Missing", "conflict": "🟡 Doc conflict",
              "not-applicable": "➖ not applicable", "unconfirmed": "❔ not confirmed"}
LANG = {".rb": "ruby", ".go": "go", ".ts": "typescript", ".tsx": "tsx", ".js": "javascript", ".jsx": "jsx", ".py": "python",
        ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".sql": "sql", ".md": "markdown", ".erb": "erb"}
AUTH = {"subscription": "Subscription mode", "api": "API mode"}


def _lang(path: str) -> str:
    dot = path.rfind(".")
    return LANG.get(path[dot:].lower(), "") if dot > path.rfind("/") else ""


def _aspect_name(manifest: dict, aspect: str) -> str:
    for a in manifest["aspects"]:
        if a["id"] == aspect:
            return a["name"]
    return aspect


def _where(f: Finding | dict) -> str:
    path, line = (f.path, f.line) if isinstance(f, Finding) else (f["path"], f["line"])
    return code(f"{path}:{line}")


def finding_marker(fid: str) -> str:
    return f"<!-- crv:finding:{fid} -->"


def comment_body(f: Finding, manifest: dict) -> str:
    repo = manifest["repo"]
    parts = [
        finding_marker(f.id),
        f"{ICON[f.severity]} **{f.severity}** · {_aspect_name(manifest, f.aspect)} · `{f.id}`",
        "",
        f"**{inline(f.title, repo, multiline=False)}**",
        "",
        inline(f.description, repo),
    ]
    if f.failure_scenario:
        parts += ["", f"**Failure scenario:** {inline(f.failure_scenario, repo)}"]
    if f.source:
        heading = f" › {cell(f.source['heading'], repo, 200)}" if f.source.get("heading") else ""
        parts += ["", f"**Source:** {code(f.source['ref'][:300])}{heading}"]
    if f.evidence and not f.inline:
        parts += ["", "**Evidence**", code_block(f.evidence, _lang(f.path))]
    if f.suggestion and f.inline:
        parts += ["", code_block(f.suggestion, "suggestion")]
    if f.withheld:
        parts += ["", f"_Withheld by the secret scan: {', '.join(f.withheld)}._"]
    return "\n".join(parts)


def comments(review: Review, manifest: dict) -> list[dict]:
    out = []
    for f in review.inline:
        c = {"path": f.path, "line": f.line, "side": "RIGHT", "body": comment_body(f, manifest)}
        if f.start_line is not None:
            c["start_line"] = f.start_line
            c["start_side"] = "RIGHT"
        out.append(c)
    return out


def _scorecard(review: Review) -> list[str]:
    lines = ["| Aspect | Outcome |", "|---|---|"]
    for row in review.scorecard:
        counts = ", ".join(f"{n} {s}" for s, n in row["counts"].items() if n)
        lines.append(f"| {row['name']} | {OUTCOME[row['outcome']]}{f' ({counts})' if counts else ''} |")
    return lines


def _since(review: Review, manifest: dict) -> list[str]:
    prev = manifest["previous"]
    if not prev:
        return []
    head = [f"**Since Round {prev['round']}:** {len(review.fixed)} fixed · {len(review.newly_acknowledged)} acknowledged · "
            f"{len(review.still_open)} still open · {len(review.new)} new"]
    if prev["reviewed_sha"] == manifest["head_sha"]:
        head.append(f"_No new commits since Round {prev['round']}._")
    detail = []
    for label, items in (("Fixed", review.fixed), ("Acknowledged", review.newly_acknowledged), ("Still open", review.still_open)):
        for p in items:
            link = f" ([thread]({p['thread']['url']}))" if p.get("thread") else ""
            detail.append(f"- {label}: `{p['id']}` {ICON[p['severity']]} {cell(p['title'], manifest['repo'], 120)} · "
                          f"{_where(p)}{link}")
    return head + ([""] + detail if detail else [])


def _outside(findings: list[Finding], manifest: dict, short: bool) -> list[str]:
    repo = manifest["repo"]
    lines = []
    for f in findings:
        lines.append(f"- {ICON[f.severity]} **{f.severity}** · {_aspect_name(manifest, f.aspect)} · `{f.id}` · {_where(f)} — "
                     f"{inline(f.title, repo, multiline=False)}")
        if not short:
            lines.append(f"  {inline(f.description, repo, multiline=False)}")
            if f.failure_scenario:
                lines.append(f"  _Failure scenario:_ {inline(f.failure_scenario, repo, multiline=False)}")
    return lines


def _docs_table(review: Review, manifest: dict) -> list[str]:
    if not review.docs_compliance:
        return []
    repo = manifest["repo"]
    lines = ["| Doc | Status | Note |", "|---|---|---|"]
    for row in review.docs_compliance:
        lines.append(f"| {code(row['doc'][:300])} | {DOC_STATUS[row['status']]} | {cell(row['note'], repo, 300)} |")
    return lines


def _doc_changes(manifest: dict) -> list[str]:
    return [f"- {code(d['path'])} (+{d['additions']} −{d['deletions']})" for d in manifest["docs"]["changed"]]


def _models(manifest: dict) -> str:
    p = manifest["profile"]
    text = f"{p['name']} profile · `{p['assess']['model']}` ({p['assess']['effort']})"
    if p["confirm"] != p["assess"]:
        text += f", confirm `{p['confirm']['model']}` ({p['confirm']['effort']})"
    scope = manifest["scope"]
    if scope["kind"] == "incremental":
        text += f" · changes since `{scope['since'][:12]}` reviewed"
    return text


def _footer(review: Review, manifest: dict, notes: list[str]) -> list[str]:
    d = {k: n for k, n in review.dropped.items() if k != "fixed_without_evidence"}
    dropped = sum(d.values())
    detail = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in d.items() if n)
    bits = [f"Round {manifest['round']}", f"reviewed `{manifest['head_sha'][:12]}`", AUTH[manifest["auth_mode"]],
            _models(manifest), f"reviewer `{manifest['reviewer_sha'][:12]}`",
            f"{dropped} Candidate(s) not posted" + (f" ({detail})" if detail else "")]
    rejected = review.dropped.get("fixed_without_evidence", 0)
    if rejected:
        bits.append(f"{rejected} \"fixed\" claim(s) rejected: the code they point at is unchanged")
    bits.append(f"[run]({manifest['run_url']})")
    lines = ["---", "<sub>" + " · ".join(bits) + "</sub>"]
    lines += [f"<sub>{cell(n, manifest['repo'], 300)}</sub>" for n in notes]
    return lines


def _section(title: str, lines: list[str]) -> list[str]:
    return ["", f"### {title}", ""] + lines if lines else []


def review_body(review: Review, manifest: dict) -> str:
    """The review body, shortened in a fixed order until it fits (I16)."""
    marker = state_codec.encode(review.state)
    title = [f"## Claude review · Round {manifest['round']}"]
    if review.nothing_to_review:
        title += ["", "Nothing reviewable changed in this pull request (deleted, binary, generated or skipped files only)."]
    if manifest["previous"] is None and manifest["round"] > 1:
        title += ["", "_The previous Round's state could not be verified, so this Round starts fresh._"]
    plan = [
        ("since", _since(review, manifest)),
        ("outside", _section("Findings outside the diff", _outside(review.outside, manifest, short=False))),
        ("docs", _section("Docs compliance", _docs_table(review, manifest))),
        ("changes", _section("Doc changes in this PR", _doc_changes(manifest))),
    ]
    sections = dict(plan)
    notes = list(review.notes)

    def assemble() -> str:
        parts = title + ([""] + _scorecard(review) if review.scorecard else [])
        for key, _ in plan:
            if sections[key]:
                parts += [""] + sections[key] if key == "since" else sections[key]
        parts += [""] + _footer(review, manifest, notes) + ["", marker]
        return "\n".join(parts)

    body = assemble()
    # Shorten in a fixed order: Doc changes, Docs table, Finding details, then Finding lines from the end.
    steps = [("changes", None), ("docs", None), ("outside", "short"), ("since", "counts")]
    for key, mode in steps:
        if len(body) <= BODY_LIMIT:
            break
        if mode == "short":
            sections[key] = _section("Findings outside the diff", _outside(review.outside, manifest, short=True))
        elif mode == "counts":
            sections[key] = sections[key][:2]
        else:
            sections[key] = []
        notes.append(f"Truncated: '{key}' section shortened to fit GitHub's size limit.")
        body = assemble()
    outside = review.outside
    while len(body) > BODY_LIMIT and outside:
        outside = outside[:-max(1, len(outside) // 4)]
        hidden = len(review.outside) - len(outside)
        sections["outside"] = _section("Findings outside the diff", _outside(outside, manifest, short=True)
                                       + [f"- … {hidden} more not shown (size limit)"])
        body = assemble()
    if len(body) > BODY_LIMIT:
        raise ValueError("review body cannot be made to fit; the state marker alone is too large")
    return body


def failure_body(message: str, manifest: dict) -> str:
    return "\n".join([
        "## Claude review · failed",
        "",
        message,
        "",
        f"No Findings were posted. [Run log]({manifest['run_url']}) · Round {manifest['round']} · "
        f"`{manifest['head_sha'][:12]}`",
    ])


def fixed_reply(fid: str, round_no: int, head_sha: str) -> str:
    return f"<!-- crv:fixed:{fid} -->\n✅ Fixed in Round {round_no} (`{head_sha[:12]}`)."
