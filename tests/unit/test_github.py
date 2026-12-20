import unittest

from crv.github import GitHub, GitHubError
from tests.fakegh import FakeGitHub


class GitHubClientTest(unittest.TestCase):
    def test_retries_server_errors_then_succeeds(self):
        f = FakeGitHub().on("GET", "/x", {"ok": 1}, status=[502, 503, 200])
        self.assertEqual(f.client().request("GET", "/x"), {"ok": 1})
        self.assertEqual(len(f.calls), 3)

    def test_gives_up_and_never_leaks_the_token(self):
        f = FakeGitHub().on("GET", "/x", {"message": "boom"}, status=[500])
        with self.assertRaises(GitHubError) as cm:
            f.client().request("GET", "/x")
        self.assertEqual(cm.exception.status, 500)
        self.assertNotIn("t0ken", str(cm.exception))
        self.assertEqual(len(f.calls), 4)

    def test_secondary_rate_limit_retry(self):
        f = FakeGitHub().on("GET", "/x", {"ok": 1}, status=[403, 200], headers={"retry-after": "1"})
        self.assertEqual(f.client().request("GET", "/x"), {"ok": 1})

    def test_ok_statuses_and_validation_errors(self):
        f = FakeGitHub().on("DELETE", "/l", {"message": "Label does not exist"}, status=404)
        f.client().request("DELETE", "/l", ok=(404,))
        f.on("POST", "/r", {"message": "Unprocessable Entity", "errors": ["Line could not be resolved"]}, status=422)
        with self.assertRaises(GitHubError) as cm:
            f.client().request("POST", "/r", {"a": 1})
        self.assertIn("Line could not be resolved", str(cm.exception))

    def test_pagination_and_limit(self):
        f = FakeGitHub().on("GET", "/items", pages=[[1, 2], [3, 4], [5]])
        self.assertEqual(list(f.client().paginate("/items")), [1, 2, 3, 4, 5])
        self.assertEqual(list(f.client().paginate("/items", limit=3)), [1, 2, 3])
        f.on("GET", "/runs", pages=[{"workflow_runs": [1]}, {"workflow_runs": [2]}])
        self.assertEqual(list(f.client().paginate("/runs", key="workflow_runs")), [1, 2])

    def test_graphql_errors_raise(self):
        f = FakeGitHub().on("POST", "/graphql", {"data": None, "errors": [{"type": "FORBIDDEN"}]})
        with self.assertRaises(GitHubError):
            f.client().graphql("query{x}", {})

    def test_requires_token(self):
        with self.assertRaises(ValueError):
            GitHub("")


if __name__ == "__main__":
    unittest.main()
