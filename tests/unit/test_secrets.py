import base64
import unittest

from crv.secrets import credential_forms, scan, scan_credential

FAKE_OAUTH = "sk-ant-oat01-" + "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lz" + "_AbCdEfGh"


class SecretsTest(unittest.TestCase):
    def test_known_formats(self):
        samples = {
            "anthropic-key": "token sk-ant-api03-abcdefgh1234",
            "github-token": "ghs_" + "a1B2" * 9,
            "github-pat": "github_pat_" + "a1B2" * 9,
            "aws-access-key": "AKIA" + "ABCDEFGHIJKLMNOP",
            "pem-block": "-----BEGIN OPENSSH PRIVATE KEY-----",
            "slack-token": "xoxb-1234567890-abcdef",
            "bearer-jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
        }
        for rule, text in samples.items():
            self.assertIn(rule, {r for r, _ in scan(text)}, rule)

    def test_entropy(self):
        self.assertTrue(scan("value=Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8LzQ"))
        clean = [
            "a3f5c2e1b4d6978012345678abcdef0123456789",                 # git SHA-1
            "a3f5c2e1b4d6978012345678abcdef0123456789a3f5c2e1b4d6978012345678",  # git SHA-256
            "ThisIsAVeryLongJavaStyleClassNameFactoryBean",               # identifier
            "test_should_return_the_correct_value_for_the_input",         # snake case
        ]
        self.assertEqual([c for c in clean if scan(c)], [])

    def test_no_false_positive_on_prefix_mention(self):
        self.assertEqual(scan("the scanner matches sk-ant- prefixes"), [])

    def test_credential_forms(self):
        raw = FAKE_OAUTH.encode()
        for leaked in (FAKE_OAUTH, base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode().rstrip("="),
                       raw.hex(), raw.hex().upper(), "…" + FAKE_OAUTH[20:32] + "…"):
            self.assertTrue(scan_credential(f"x {leaked} y", FAKE_OAUTH), leaked[:20])
        self.assertEqual(scan_credential("format is sk-ant-oat01-<secret>", FAKE_OAUTH), [])
        self.assertTrue(all(len(f) >= 12 for f in credential_forms(FAKE_OAUTH)))
        with self.assertRaises(ValueError):
            credential_forms("short")

    def test_results_do_not_contain_the_secret(self):
        for rule, offset in scan_credential(FAKE_OAUTH, FAKE_OAUTH) + scan(FAKE_OAUTH):
            self.assertNotIn(FAKE_OAUTH[13:25], rule)
            self.assertIsInstance(offset, int)


if __name__ == "__main__":
    unittest.main()
