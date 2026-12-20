"""The Round state marker carried at the end of every posted review body (I10).

Format: `<!-- crv:state v1 run=<run_id> <base64(zlib(JSON))> -->`. Base64 has no `-`, so the payload
can't close the comment early. `decode` accepts only a marker that is the very end of the body, and
refuses payloads that decompress past `MAX_JSON` bytes.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import zlib

MARKER_RE = re.compile(r"<!-- crv:state v1 run=([0-9]{1,20}) ([A-Za-z0-9+/=]{1,40000}) -->\s*\Z")
MAX_MARKER = 30_000
MAX_JSON = 1_000_000
MAX_FINDINGS = 300
EXCERPT_STEPS = (200, 80, 0)


def _pack(state: dict) -> str:
    raw = json.dumps(state, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode()
    payload = base64.b64encode(zlib.compress(raw, 9)).decode()
    return f"<!-- crv:state v1 run={int(state['run'])} {payload} -->"


def encode(state: dict) -> str:
    """The marker, with excerpts shortened in steps until it fits `MAX_MARKER`."""
    for limit in EXCERPT_STEPS:
        trimmed = {**state, "findings": [{**f, "excerpt": f.get("excerpt", "")[:limit]} for f in state["findings"]]}
        marker = _pack(trimmed)
        if len(marker) <= MAX_MARKER:
            return marker
    raise ValueError(f"state for {len(state['findings'])} Findings does not fit in {MAX_MARKER} characters")


def decode(body: str) -> dict | None:
    """The state at the end of `body`, or None if absent or malformed. The caller must still verify
    that `run` is a run of this workflow in this repository before trusting it (I10)."""
    m = MARKER_RE.search(body or "")
    if not m:
        return None
    try:
        packed = base64.b64decode(m.group(2), validate=True)
        d = zlib.decompressobj()
        raw = d.decompress(packed, MAX_JSON)
        if d.unconsumed_tail or not d.eof:
            return None
        state = json.loads(raw)
    except (binascii.Error, ValueError, zlib.error):
        return None
    if not isinstance(state, dict) or state.get("v") != 1 or str(state.get("run")) != m.group(1):
        return None
    findings = state.get("findings")
    if not isinstance(findings, list) or len(findings) > MAX_FINDINGS:
        return None
    return state
