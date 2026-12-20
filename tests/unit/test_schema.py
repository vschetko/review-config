import unittest

from crv.schema import Schema, SchemaError, ValidationError

FINDING = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "severity", "line"],
    "properties": {
        "id": {"type": "string", "pattern": "^[a-z0-9-]+$", "maxLength": 40},
        "severity": {"enum": ["blocker", "major", "minor", "nit"]},
        "line": {"type": "integer", "minimum": 1},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 2, "uniqueItems": True},
        "note": {"type": ["string", "null"]},
    },
}


class SchemaTest(unittest.TestCase):
    def setUp(self):
        self.s = Schema(FINDING)

    def test_valid(self):
        self.s.validate({"id": "core-1", "severity": "major", "line": 3, "tags": ["a"], "note": None})

    def test_reports_every_error(self):
        errs = self.s.errors({"id": "BAD ID", "severity": "huge", "line": 0, "extra": 1})
        self.assertEqual(len(errs), 4, errs)

    def test_missing_required(self):
        with self.assertRaises(ValidationError) as cm:
            self.s.validate({"id": "a", "severity": "minor"})
        self.assertIn("missing required property 'line'", cm.exception.errors[0])

    def test_bool_is_not_integer(self):
        self.assertTrue(self.s.errors({"id": "a", "severity": "minor", "line": True}))

    def test_array_rules(self):
        self.assertTrue(self.s.errors({"id": "a", "severity": "minor", "line": 1, "tags": ["x", "x"]}))
        self.assertTrue(self.s.errors({"id": "a", "severity": "minor", "line": 1, "tags": ["x", "y", "z"]}))
        self.assertTrue(self.s.errors({"id": "a", "severity": "minor", "line": 1, "tags": [1]}))

    def test_unknown_keyword_rejected_at_load(self):
        for bad in ({"type": "object", "oneOf": []}, {"type": "strnig"}, {"properties": {"a": {"format": "uri"}}},
                    {"pattern": "("}, []):
            with self.assertRaises(SchemaError):
                Schema(bad)


if __name__ == "__main__":
    unittest.main()
