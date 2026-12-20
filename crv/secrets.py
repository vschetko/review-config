"""Secret scanning for anything the pipeline posts or uploads (I8, A17).

`scan` looks for known credential formats and for random-looking tokens. `scan_credential` looks for
one known credential value, also base64- or hex-encoded, or as any 12-character piece of its secret
part. A hit never reveals the matched text: results name the rule and the position only.
"""
from __future__ import annotations

import base64
import math
import re
from collections import Counter

PATTERNS = [
    ("anthropic-key", re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("pem-block", re.compile(r"-----BEGIN [A-Z0-9 ]{3,40}-----")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("bearer-jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]
TOKEN_RE = re.compile(r"[A-Za-z0-9+/_=-]{33,}")
ENTROPY_BITS = 4.5
PREFIX_RE = re.compile(r"^sk-ant-[a-z]+[0-9]*-")


def _entropy(s: str) -> float:
    counts = Counter(s)
    return -sum(c / len(s) * math.log2(c / len(s)) for c in counts.values())


def _random_looking(token: str) -> bool:
    core = token.strip("=-_")
    return (len(core) >= 33 and _entropy(core) > ENTROPY_BITS and any(c.isdigit() for c in core)
            and any(c.isupper() for c in core) and any(c.islower() for c in core))


def scan(text: str) -> list[tuple[str, int]]:
    """Return (rule, offset) for every suspected secret in `text`."""
    hits = [(name, m.start()) for name, rx in PATTERNS for m in rx.finditer(text)]
    hits += [("high-entropy", m.start()) for m in TOKEN_RE.finditer(text) if _random_looking(m.group())]
    return sorted(set(hits), key=lambda h: h[1])


def credential_forms(credential: str) -> list[str]:
    """Every encoding of `credential` that `scan_credential` looks for, longest first."""
    if len(credential) < 16:
        raise ValueError("credential too short to scan for safely")
    raw = credential.encode()
    forms = {credential, raw.hex(), raw.hex().upper()}
    for enc in (base64.b64encode, base64.urlsafe_b64encode):
        b = enc(raw).decode()
        forms |= {b, b.rstrip("=")}
    m = PREFIX_RE.match(credential)
    secret = credential[m.end() if m else 0:]
    forms |= {secret[i:i + 12] for i in range(0, max(0, len(secret) - 11))}
    return sorted(forms, key=len, reverse=True)


def scan_credential(text: str, credential: str) -> list[tuple[str, int]]:
    """Return (form, offset) if `credential` appears in `text` in any form. Form names are generic."""
    hits = []
    for i, form in enumerate(credential_forms(credential)):
        pos = text.find(form)
        if pos >= 0:
            hits.append(("credential-full" if form == credential else f"credential-form-{i}", pos))
    return hits
