# review-config

A central, label-triggered AI code reviewer for my repositories, built on GitHub Actions and Claude Code.

A Maintainer adds the `claude-review` label to a pull request. A **Review** then assesses the change from several **Aspects**: correctness, security, docs compliance, tests, style, performance, and database, API and operations impact when relevant. It posts one advisory GitHub review with inline **Findings** and a **Scorecard**. Adding the label again starts the next **Round**, which reports what was fixed, acknowledged, still open or new.

## Status

**Phase 2 done:** the deterministic pipeline runs end to end, with stand-ins in place of the model (see PLAN §18). Phase 3 adds the real model jobs, starting with the lean profile for Subscription mode (PLAN §3.1). Not for use on real repositories yet.

- [PLAN.md](PLAN.md): the full plan, with invariants, threat model, spike evidence and phases
- [GLOSSARY.md](GLOSSARY.md): the terms used everywhere in this repo
- [docs/adr/](docs/adr/): architecture decisions

## Design in one paragraph

The workflow, not the model, decides what runs. Claude runs read-only (`--restricted`, only `Read`/`Grep`/`Glob`, no GitHub token, in a read-only container) and returns structured JSON. Small deterministic jobs gather the inputs and post the output. Everything the model writes is validated, clamped and sanitized before it is posted, and a Review never blocks a merge. See [ADR 0001](docs/adr/0001-reviewer-is-read-only.md) and [ADR 0002](docs/adr/0002-workflow-orchestrates-aspects-cli-in-container.md).

## Development

Python 3.12+, standard library only. No install step.

```
python3 -m unittest discover -s tests -t .
ci/install-tools.sh /tmp/crv-bin && /tmp/crv-bin/actionlint && /tmp/crv-bin/zizmor --offline .
```
