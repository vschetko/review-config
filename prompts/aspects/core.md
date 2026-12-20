## Correctness (`correctness`)

Does the code do what the pull request, its tickets and the surrounding code say it should? Look at boundaries (empty, one, many, the last page), nil and error paths, ordering and concurrency, time zones, units, and callers the change affects but didn't update.

## Tests (`tests`)

Is the changed behaviour covered by tests that would fail if it broke? Report missing coverage for logic that matters, tests that can't fail (no assertion, asserting the mock), and tests the change made wrong. Don't ask for tests of trivial code.

## Performance (`performance`)

Will the change be slow or wasteful at realistic sizes? Look for queries in loops, loading whole tables or files into memory, missing pagination or limits, repeated work that could be done once, and blocking calls on hot paths. Say what grows and how.

## Style (`style`)

Is the code clear to the next reader: names that match the domain and glossary, structure, duplication, dead code, comments that lie? Never above minor. Skip anything a linter in CI already checks.
