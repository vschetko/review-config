"""Static rules for the pipeline code (I4): standard library only, no shell, no dynamic code."""
import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = sorted((ROOT / "crv").rglob("*.py"))
BANNED_CALLS = {"eval", "exec", "compile", "__import__"}
BANNED_ATTRS = {("os", "system"), ("os", "popen"), ("subprocess", "getoutput"), ("subprocess", "getstatusoutput")}


class CodebaseRulesTest(unittest.TestCase):
    def test_there_is_code(self):
        self.assertTrue(SOURCES)

    def test_standard_library_only(self):
        allowed = set(sys.stdlib_module_names) | {"crv", "__future__"}
        for path in SOURCES:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module or ""]
                for name in names:
                    self.assertIn(name.split(".")[0], allowed, f"{path}: non-stdlib import {name}")

    def test_commit_id_format_is_defined_once(self):
        """Commit IDs have 40 or 64 digits; a second pattern would forget one of them."""
        for path in SOURCES:
            if path.name != "gitrepo.py":
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"\[0-9a-f\]\{(?:40|64)\}", str(path))

    def test_no_shell_or_dynamic_code(self):
        for path in SOURCES:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if isinstance(f, ast.Name):
                    self.assertNotIn(f.id, BANNED_CALLS, f"{path}:{node.lineno}: {f.id}()")
                if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                    self.assertNotIn((f.value.id, f.attr), BANNED_ATTRS, f"{path}:{node.lineno}")
                for kw in node.keywords:
                    if kw.arg == "shell":
                        self.fail(f"{path}:{node.lineno}: shell= keyword is banned")


if __name__ == "__main__":
    unittest.main()
