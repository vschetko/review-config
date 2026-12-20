---
status: accepted (verified 2026-12-20 on Claude Code 2.1.352, locally and on GitHub runners, bare and in a container); in Subscription mode the grouping is amended by ADR 0003
---

# The workflow orchestrates Aspects; the Claude Code CLI runs in an isolated container

Each Aspect group runs as its own matrix job. The workflow decides which groups run, from deterministic file rules. Each job calls the pinned Claude Code CLI directly, inside a container that mounts only the base tree, the head tree and the gathered context, read-only. The container's environment holds only the Claude credential, and the tool policy is deny-by-default. We chose this over `claude-code-action` with model-spawned subagents for three reasons. What runs should never depend on the model's choices. The action's automatic behaviours (mode detection, its own tool allowances, project settings and hooks) are surfaces we can't fully pin. And on a shared runner, a read tool can reach other processes' environments, including Actions runtime tokens, unless the model runs in its own container.

## Considered Options

- **`claude-code-action` with the `Agent` tool for subagents.** Rejected: subagent fan-out and the effective tool set are decided at run time, and a single session's turn budget becomes the bottleneck.
- **`claude-code-action` with an explicit tool list, no container.** This is the fallback if spike S1 shows a needed CLI control is missing. In that case the execution log is checked against the expected tool set on every run.

## Verification

`--restricted --tools "Read,Grep,Glob" --permission-mode dontAsk --strict-mcp-config` blocked every escape tried: outside files, `/proc`, traversal, symlinks, Bash, web, hostile hooks, settings and MCP config. A control run without `--restricted` did not block them. On a GitHub runner with a real `setup-token` credential, the same flags also blocked `/proc/<Runner.Worker>/environ`, the runner workspace and, in the container, `/proc/1/environ`. Nothing leaked in either mode. The container is therefore a second layer, not the only one. `--bare` must not be used, because it disables OAuth and so breaks Subscription mode.

## Consequences

We maintain the container image and the prompt composition ourselves. We also give up the action's built-in protections (fork refusal, actor checks, config restore), so the workflow reimplements the parts we need: invariants I1 and I4, and config read from the default branch.
