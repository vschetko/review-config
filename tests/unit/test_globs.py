import unittest

from crv.globs import GlobError, compile_glob, match


class GlobTest(unittest.TestCase):
    def test_semantics(self):
        yes = [("db/migrate/**", "db/migrate/2026_x.rb"), ("db/migrate/**", "db/migrate/a/b.rb"),
               ("**/*.sql", "x.sql"), ("**/*.sql", "a/b/x.sql"), ("db/*_schema.rb", "db/cache_schema.rb"),
               ("**/openapi*.{yml,yaml,json}", "api/openapi.v1.yaml"), ("Dockerfile*", "Dockerfile.prod"),
               ("a/**/b", "a/b"), ("a/**/b", "a/x/y/b"), ("**", "anything/at/all"), ("x?.rb", "x1.rb"),
               (".github/workflows/**", ".github/workflows/ci.yml")]
        no = [("Dockerfile*", "sub/Dockerfile"), ("db/*_schema.rb", "db/x/cache_schema.rb"), ("*.rb", "a/b.rb"),
              ("app/models/**", "app/models_old/x.rb"), ("**/*.sql", "x.sqlite"), ("a/**/b", "a/xb"),
              ("x?.rb", "x/.rb"), ("[ab].rb", "a.rb"), ("**/openapi*.{yml,yaml}", "openapi.json")]
        for p, s in yes:
            self.assertTrue(match(p, s), (p, s))
        for p, s in no:
            self.assertFalse(match(p, s), (p, s))
        self.assertTrue(match("[ab].rb", "[ab].rb"))

    def test_invalid(self):
        for p in ("", "/abs", "a//b", "a/**b", "{a", "a}", "{a}", "{a,{b,c}}", "{a,b/c}", "a\\b", "x" * 301, "dir/"):
            with self.assertRaises(GlobError, msg=p):
                compile_glob(p)

    def test_no_catastrophic_backtracking(self):
        import time
        t = time.monotonic()
        match("**/**/**/**/**/**/**/x", "a/" * 200 + "y")
        self.assertLess(time.monotonic() - t, 1.0)


if __name__ == "__main__":
    unittest.main()
