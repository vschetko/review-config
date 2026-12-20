"""A small GitHub REST/GraphQL client: standard library only, retries, pagination, no token in errors.

The transport is injectable so tests replay recorded responses without a network.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Iterator

API = "https://api.github.com"
Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict, bytes]]
LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
RETRY_STATUSES = {500, 502, 503, 504}


class GitHubError(Exception):
    def __init__(self, status: int, method: str, path: str, message: str):
        super().__init__(f"GitHub {method} {path} -> {status}: {message[:300]}")
        self.status = status
        self.message = message


def urllib_transport(method: str, url: str, headers: dict, data: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read()


class GitHub:
    def __init__(self, token: str, transport: Transport = urllib_transport, sleep: Callable[[float], None] = time.sleep,
                 retries: int = 3):
        if not token:
            raise ValueError("no GitHub token")
        self._token = token
        self._transport = transport
        self._sleep = sleep
        self._retries = retries

    def _send(self, method: str, url: str, body, accept: str) -> tuple[int, dict, object]:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": accept,
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "crv-reviewer"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        for attempt in range(self._retries + 1):
            status, rheaders, raw = self._transport(method, url, headers, data)
            limited = status == 429 or (status == 403 and (rheaders.get("retry-after")
                                                          or rheaders.get("x-ratelimit-remaining") == "0"))
            if (status in RETRY_STATUSES or limited) and attempt < self._retries:
                wait = rheaders.get("retry-after")
                self._sleep(min(60.0, float(wait)) if wait and wait.isdigit() else 2.0 * 2 ** attempt)
                continue
            try:
                payload = json.loads(raw) if raw else None
            except ValueError:
                payload = raw.decode(errors="replace")
            return status, rheaders, payload
        raise AssertionError("unreachable")

    def request(self, method: str, path: str, body=None, params: dict | None = None,
                accept: str = "application/vnd.github+json", ok: tuple[int, ...] = ()) -> object:
        """Return the decoded JSON. Statuses in `ok` (e.g. 404 for an idempotent delete) don't raise."""
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        status, _, payload = self._send(method, url, body, accept)
        if status >= 400 and status not in ok:
            msg = payload.get("message", "") if isinstance(payload, dict) else str(payload)
            if isinstance(payload, dict) and payload.get("errors"):
                msg += " " + json.dumps(payload["errors"])[:300]
            raise GitHubError(status, method, path, msg)
        return payload

    def paginate(self, path: str, params: dict | None = None, key: str | None = None, limit: int = 5000) -> Iterator:
        """Yield items across pages. `key` selects the list inside an object response (e.g. workflow_runs)."""
        url = API + path + "?" + urllib.parse.urlencode({"per_page": 100, **(params or {})})
        count = 0
        while url:
            if not url.startswith(API + "/"):
                raise GitHubError(0, "GET", path, "pagination left the API host")
            status, headers, payload = self._send("GET", url, None, "application/vnd.github+json")
            if status >= 400:
                raise GitHubError(status, "GET", path, str(payload)[:300])
            items = payload[key] if key else payload
            for item in items:
                yield item
                count += 1
                if count >= limit:
                    return
            m = LINK_NEXT_RE.search(headers.get("link", ""))
            url = m.group(1) if m else None

    def graphql(self, query: str, variables: dict) -> dict:
        status, _, payload = self._send("POST", API + "/graphql", {"query": query, "variables": variables},
                                        "application/vnd.github+json")
        if status >= 400 or not isinstance(payload, dict) or payload.get("errors"):
            errors = payload.get("errors") if isinstance(payload, dict) else payload
            raise GitHubError(status, "POST", "/graphql", json.dumps(errors)[:300])
        return payload["data"]
