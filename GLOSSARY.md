# Code Review Agent

A central reviewer that the owner's repositories call to review pull requests on request. It reports problems and checks the change against the project's own docs, but never decides whether a change may be merged.

## Reviews

**Review**:
One run of the reviewer on one pull request, started by a Maintainer adding the review label.
_Avoid_: CR, scan, audit

**Maintainer**:
A person allowed to start Reviews and acknowledge Findings in a repository. Anyone else's labels, replies and resolutions are ignored.
_Avoid_: owner, admin, collaborator

**Round**:
The nth Review of the same pull request. Each Round reports which earlier Findings are fixed, acknowledged or still open, and which are new.
_Avoid_: pass, iteration, re-review

**Candidate**:
A possible Finding proposed while assessing an Aspect and not yet confirmed against the code. Candidates that can't be confirmed are dropped and only counted.
_Avoid_: draft finding, low-confidence finding

**Finding**:
One problem a Review reports, tied to a place in the code and carrying a Severity.
_Avoid_: issue (that word means a GitHub Issue), remark, comment

**Acknowledged**:
The status of a Finding that a Maintainer accepted as it is, either by replying `/ack` with a reason or by resolving its thread. Later Rounds list it once and don't raise it again.
_Avoid_: dismissed, won't fix, ignored

**Severity**:
How much a Finding matters: blocker, major, minor or nit.
_Avoid_: priority, level

**Nit**:
The lowest Severity, for a matter of taste such as formatting. Nits are hidden unless the repository asks for them.
_Avoid_: style issue (Style is an Aspect, and its Findings can be minor)

## Aspects

**Aspect**:
One angle every Review assesses the whole pull request from, such as Security, Style or Database impact.
_Avoid_: role, lens, dimension, category

**Language**:
The programming language of a changed file. It decides what idiomatic and safe code looks like within every Aspect, and is chosen per changed file, not per repository.
_Avoid_: role, stack

**Triggered aspect**:
An Aspect that is assessed only when the pull request changes the kind of files it covers, such as Database impact when a migration changes.
_Avoid_: optional aspect, conditional check

**Repository aspect**:
A Triggered aspect that one repository defines for itself, with its own instructions, such as a simulation-determinism audit.
_Avoid_: custom role, repo plugin

**Style**:
The Aspect covering what linters can't see: naming against the repository's glossary, consistency with existing patterns, duplication, dead code, misleading comments and needless complexity. Its Findings are never above minor.
_Avoid_: formatting, lint

**Scorecard**:
The opening part of a Review's summary, giving each Aspect's outcome: clean, minor only, blocking, not triggered, no relevant Docs, or failed. An Aspect that didn't complete is never shown as clean.
_Avoid_: report card, overview

## Docs compliance

**Doc**:
Any written statement of intended behaviour or rules that a change is checked against, such as an ADR, a spec, a README, a glossary or an agent instruction file.
_Avoid_: documentation, spec (when meaning docs in general)

**Doc mismatch**:
A Finding raised when the code and a Doc disagree. It cites both and leaves it to the author to decide which one to fix.
_Avoid_: violation, outdated docs

**Ticket**:
The GitHub Issue that a pull request says it delivers.
_Avoid_: Jira ticket, story, task

**Missing**:
The status of a behaviour that the pull request or its Ticket says is included but the code doesn't contain.
_Avoid_: not implemented, incomplete

**Doc conflict**:
The status of two Docs that disagree with each other about the same behaviour. It is reported, never settled by the reviewer.
_Avoid_: contradiction, inconsistency

## Billing

**Auth mode**:
Which credential pays for a Review: **Subscription mode** (the owner's Claude subscription, the default) or **API mode** (a Claude API key billed per token).
_Avoid_: local mode, local subscription

**Review profile**:
How much work a Review does, set by its Auth mode: **lean** (Subscription mode) assesses every Aspect in one pass to fit the subscription's usage limits; **full** (API mode) assesses each Aspect group separately. Both report the same Scorecard.
_Avoid_: tier, plan, mode (Auth mode is a different term)
