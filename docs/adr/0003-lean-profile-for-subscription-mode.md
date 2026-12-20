---
status: accepted (2026-12-20); amends ADR 0002 for Subscription mode
---

# Subscription mode uses a lean profile: one assess job for every Aspect

In Subscription mode a Review runs every Aspect in a single `assess` job (Opus, medium effort, a smaller Docs budget, the diff with surrounding lines given up front), then a narrow confirm job on Sonnet at low effort. API mode keeps one matrix job per Aspect group, as in ADR 0002. We chose this because the owner is on a Claude Pro plan whose 5-hour and weekly limits are shared with their own Claude use. The per-group design re-reads the same diff, files and Docs in every job, and would take an estimated 30–60% of a 5-hour window per Review. The lean profile targets 10% or less.

## Considered Options

- **Keep the per-group matrix and switch it to Sonnet.** Rejected: it halves the price per token but keeps the repeated reads, which are the larger cost.
- **One assess job and no confirm job.** Rejected: unconfirmed Candidates would be posted, which breaks the precision rules (I6) for a small saving.
- **Upgrade the plan or use API mode only.** Left to the owner. API mode stays available per PR with the `claude-review-api` label.

## Consequences

One job sees every Aspect, so each Aspect gets less of the model's attention; the release gates (§17) decide whether that is good enough, and the first fallback is a separate Security job. One failed call shows every Aspect as failed. The workflow still decides which Aspects run, and the Scorecard keeps one row per Aspect. Large PRs (over 1,500 changed lines) need API mode.
