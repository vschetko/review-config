"""A fake GitHub transport: routes by (method, path), records every call, supports Link pagination."""
import json
import urllib.parse

from crv.github import API, GitHub


class FakeGitHub:
    def __init__(self):
        self.routes = {}
        self.calls = []

    def on(self, method, path, payload=None, status=200, headers=None, pages=None):
        """`pages`: a list of payload lists served with Link headers. A list value for `status` is a sequence."""
        self.routes[(method, path)] = {"payload": payload, "status": status, "headers": headers or {}, "pages": pages}
        return self

    def __call__(self, method, url, headers, data):
        parsed = urllib.parse.urlparse(url)
        path = parsed.path
        query = dict(urllib.parse.parse_qsl(parsed.query))
        body = json.loads(data) if data else None
        self.calls.append((method, path, body, query))
        assert headers["Authorization"].startswith("Bearer ")
        route = self.routes.get((method, path))
        if route is None:
            return 404, {}, b'{"message":"Not Found"}'
        status = route["status"]
        if isinstance(status, list):
            status = status.pop(0) if len(status) > 1 else status[0]
        if route["pages"] is not None:
            page = int(query.get("page", "1"))
            items = route["pages"][page - 1]
            hdrs = {}
            if page < len(route["pages"]):
                q = urllib.parse.urlencode({**query, "page": page + 1})
                hdrs["link"] = f'<{API}{path}?{q}>; rel="next"'
            return status, hdrs, json.dumps(items).encode()
        return status, route["headers"], json.dumps(route["payload"]).encode() if route["payload"] is not None else b""

    def client(self):
        return GitHub("t0ken", transport=self, sleep=lambda s: None)

    def made(self, method, path_prefix=""):
        return [c for c in self.calls if c[0] == method and c[1].startswith(path_prefix)]
