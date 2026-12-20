# Severity

| Severity | Use it when | Examples |
|---|---|---|
| blocker | It will cause data loss, a security breach, an outage or a crash on a main path, or a broken build or deploy. | SQL injection on user input; a migration that drops a column still in use |
| major | Wrong behaviour in a realistic case; a Doc mismatch; Missing; a security weakness with no immediate exploit; a risky migration. | off-by-one on pagination; a retry count that differs from the spec |
| minor | An unlikely edge case or a maintainability problem. | a misleading name against the glossary; duplicated logic |
| nit | Taste. | a wording preference |

Security Findings and Doc mismatches start at major. Style Findings are never above minor. Pick the lowest Severity that is honest: the second reviewer can lower a Severity but never raise it.
