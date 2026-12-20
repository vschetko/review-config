import json
import unittest

from crv import claude

CRED = "sk-ant-oat01-" + "Q" * 20 + "abcdEFGH1234ijkl" + "Z" * 40
OUT = {"candidates": [], "docs_compliance": []}


def result(**over):
    d = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 7, "total_cost_usd": 0.31,
         "structured_output": OUT}
    d.update(over)
    return json.dumps(d)


class ClassifyTest(unittest.TestCase):
    def test_s4_table(self):
        cases = [
            (0, result(), "ok"),
            (0, result(structured_output=None), "no_output"),
            (1, result(is_error=True, api_error="no_credential", structured_output=None), "credential_missing"),
            (1, result(is_error=True, api_error_status=401, structured_output=None), "credential_rejected"),
            (1, result(is_error=True, api_error_type="authentication_error", structured_output=None), "credential_rejected"),
            (1, result(is_error=True, api_error_status=404, structured_output=None), "model_unavailable"),
            (1, result(is_error=True, subtype="error_max_budget_usd", structured_output=None), "budget_exceeded"),
            (1, result(is_error=True, subtype="error_max_turns", structured_output=None), "turns_exceeded"),
            (1, result(is_error=True, api_error_status=429, structured_output=None), "limit_reached"),
            (1, result(is_error=True, api_error_status=529, structured_output=None), "transient"),
            (0, result(subtype="success", is_error=True, api_error_status=503, structured_output=None), "transient"),
            (2, "not json", "unknown"),
            (1, "", "no_output"),
            (1, result(is_error=True, structured_output=None, terminal_reason="weird"), "unknown"),
        ]
        for code, out, want in cases:
            with self.subTest(want=want, out=out[:60]):
                self.assertEqual(claude.classify(code, out).cls, want)
        self.assertEqual(claude.classify(0, result()).usage, {"turns": 7, "cost_usd": 0.31})


class RunTest(unittest.TestCase):
    def runner(self, *outputs):
        calls = []
        seq = list(outputs)

        def run(argv, env):
            calls.append((argv, env))
            code, out = seq.pop(0) if len(seq) > 1 else seq[0]
            return code, out, ""
        return run, calls

    def go(self, runner, errors=lambda o: []):
        return claude.run(["x"], {}, CRED, errors, runner=runner, sleep=lambda s: None)

    def test_retries(self):
        r, calls = self.runner((0, result(api_error_status=500, is_error=True, structured_output=None)), (0, result()))
        out = self.go(r)
        self.assertEqual((out.cls, len(calls), out.usage["attempts"]), ("ok", 2, 2))
        r, calls = self.runner((0, result(api_error_status=500, is_error=True, structured_output=None)))
        self.assertEqual((self.go(r).cls, len(calls)), ("transient", 3))
        r, calls = self.runner((0, result(structured_output=None)))
        self.assertEqual((self.go(r).cls, len(calls)), ("no_output", 2))
        r, calls = self.runner((0, result(api_error_status=429, is_error=True, structured_output=None)))
        self.assertEqual((self.go(r).cls, len(calls)), ("limit_reached", 1))
        r, calls = self.runner((0, result()))
        out = self.go(r, errors=lambda o: ["bad"])
        self.assertEqual((out.cls, len(calls)), ("invalid", 2))

    def test_output_with_the_credential_is_discarded(self):
        for leak in (CRED, CRED[13:40], __import__("base64").b64encode(CRED.encode()).decode()):
            r, _ = self.runner((0, result(structured_output={"candidates": [{"title": leak}], "docs_compliance": []})))
            out = self.go(r)
            self.assertEqual((out.cls, out.output), ("credential_leak", None))
            self.assertNotIn(leak, json.dumps(claude.result(out)))

    def test_stderr_diagnostic_is_short_and_never_the_credential(self):
        def run(argv, env):
            return 1, "", "Error: --json-schema is not a valid JSON Schema\nstack..."
        out = claude.run(["x"], {}, CRED, lambda o: [], runner=run, sleep=lambda s: None)
        self.assertEqual((out.cls, out.detail), ("no_output", "exit 1, no JSON; Error: --json-schema is not a valid JSON Schema"))
        self.assertIn("withheld", claude.diagnostic(f"token {CRED}", CRED))

    def test_schema_meta_keys_are_dropped_for_the_cli(self):
        schema = json.load(open("schema/candidates.schema.json"))
        self.assertIn("$schema", schema)
        argv = claude.cli_args("p", schema, {"model": "m", "effort": "low", "max_turns": 1, "budget_usd": 1}, [])
        sent = json.loads(argv[argv.index("--json-schema") + 1])
        self.assertNotIn("$schema", sent)
        self.assertEqual(sent["properties"], schema["properties"])

    def test_command_lines(self):
        job = {"model": "claude-opus-5-5", "effort": "medium", "max_turns": 15, "budget_usd": 1.5}
        argv = claude.docker_args({"/r/head": "/w/head"}, "CLAUDE_CODE_OAUTH_TOKEN") + \
            claude.cli_args("PROMPT", {"type": "object"}, job, ["/w/head"])
        for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence", "--read-only", "no-new-privileges"):
            self.assertIn(flag, argv)
        self.assertNotIn("--bare", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(argv[argv.index("--effort") + 1], "medium")
        self.assertIn("/r/head:/w/head:ro", argv)
        self.assertEqual(argv[argv.index("CLAUDE_CODE_OAUTH_TOKEN") - 1], "-e")   # by name, never by value
        self.assertFalse(any("=" in a and a.startswith("CLAUDE_CODE_OAUTH_TOKEN") for a in argv))


if __name__ == "__main__":
    unittest.main()
