"""Rendered output must match the committed snapshots byte for byte. UPDATE_GOLDEN=1 rewrites them."""
import json
import os
import unittest
from pathlib import Path

from crv.render import comments, failure_body, review_body
from crv.review import build
from tests.golden.cases import CASES

EXPECTED = Path(__file__).parent / "expected"


def render(name: str) -> dict:
    m, groups, c = CASES[name]()
    r = build(m, groups, c)
    if r.failure:
        return {"failure": failure_body(r.failure, m)}
    return {"body": review_body(r, m), "comments": comments(r, m),
            "fixed": [p["id"] for p in r.fixed], "state": r.state}


class GoldenTest(unittest.TestCase):
    def test_cases(self):
        for name in CASES:
            with self.subTest(name):
                got = json.dumps(render(name), indent=2, ensure_ascii=False) + "\n"
                path = EXPECTED / f"{name}.json"
                if os.environ.get("UPDATE_GOLDEN") == "1":
                    path.write_text(got, encoding="utf-8")
                self.assertEqual(path.read_text(encoding="utf-8"), got, f"golden mismatch: {name}")


if __name__ == "__main__":
    unittest.main()
