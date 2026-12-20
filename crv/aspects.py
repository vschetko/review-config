"""The fixed vocabulary: Severities, Aspects and the Aspect groups that assess them."""
from __future__ import annotations

SEVERITIES = ["blocker", "major", "minor", "nit"]
RANK = {s: i for i, s in enumerate(SEVERITIES)}

# Built-in Aspects in Scorecard order: id -> display name.
ASPECTS = {
    "correctness": "Correctness",
    "tests": "Tests",
    "performance": "Performance",
    "style": "Style",
    "security": "Security",
    "docs-compliance": "Docs compliance",
    "database-impact": "Database impact",
    "api-compatibility": "API compatibility",
    "operations": "Operations",
}
CORE = ["correctness", "tests", "performance", "style"]
ALWAYS = CORE + ["security", "docs-compliance"]
TRIGGERED = ["database-impact", "api-compatibility", "operations"]
CAPS = {"style": "minor"}  # the highest Severity an Aspect may report


def cap(aspect: str, severity: str) -> str:
    limit = CAPS.get(aspect)
    return limit if limit and RANK[severity] < RANK[limit] else severity


def lower(a: str, b: str) -> str:
    """The less severe of two Severities."""
    return a if RANK[a] >= RANK[b] else b
