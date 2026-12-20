# The reviewer is read-only; workflow steps post its results

Claude runs with read-only tools (no shell, no network, no write or posting tools) and returns its Review as structured output. Deterministic workflow steps gather the inputs beforehand and post the comments afterwards as `github-actions[bot]`. The target repositories are public and the reviewer reads text we don't fully control (pull request content, Docs, Tickets), so a prompt injection must have no tool to leak a secret or change anything with. We accept that comments don't carry the Claude identity, and that posting logic is ours to maintain instead of the action's built-in comment tools.

## Considered Options

- **Let Claude post through the action's inline-comment tool and `gh pr comment`.** Rejected: shell access lets an injected instruction expand environment variables into a public comment.
