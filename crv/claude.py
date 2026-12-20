"""Run the pinned Claude Code CLI in the reviewer container and classify what came back (PLAN §10, S1–S4).

The CLI flags are the ones the spike verified (S1/S2): read-only tools, `--restricted`, `dontAsk`, no
MCP, no `--bare` (it would break Subscription mode). The container mounts the trees and the context
read-only and gets exactly one credential, passed by name so its value never appears on a command
line. Raw model output is never printed: only the classification and usage numbers are (I4, A17).
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field

from crv.secrets import scan_credential

IMAGE = "crv-reviewer:local"
CREDENTIALS = {"subscription": "CLAUDE_CODE_OAUTH_TOKEN", "api": "ANTHROPIC_API_KEY"}
STOP_CLASSES = ("credential_missing", "credential_rejected", "model_unavailable", "limit_reached", "credential_leak")
TIMEOUT = 14 * 60


@dataclass
class Outcome:
    cls: str                      # ok | no_output | transient | budget_exceeded | turns_exceeded | unknown | STOP_CLASSES
    output: dict | None = None
    usage: dict = field(default_factory=dict)
    detail: str = ""

    @property
    def stop(self) -> bool:
        return self.cls in STOP_CLASSES


def cli_schema(schema: dict) -> dict:
    """The schema as the CLI accepts it: its validator doesn't load the draft named in `$schema`
    (found by the first real run), so the meta keys are dropped. The keywords are unchanged."""
    return {k: v for k, v in schema.items() if k not in ("$schema", "$id")}


def cli_args(prompt: str, schema: dict, job: dict, add_dirs: list[str]) -> list[str]:
    args = ["claude", "-p", prompt, "--model", job["model"], "--effort", job["effort"], "--restricted",
            "--tools", "Read,Grep,Glob", "--permission-mode", "dontAsk", "--strict-mcp-config"]
    for d in add_dirs:
        args += ["--add-dir", d]
    args += ["--max-turns", str(int(job["max_turns"])), "--max-budget-usd", f"{float(job['budget_usd']):.2f}",
             "--output-format", "json", "--json-schema", json.dumps(cli_schema(schema), separators=(",", ":")),
             "--no-session-persistence"]
    return args


def docker_args(mounts: dict[str, str], credential_name: str, image: str = IMAGE) -> list[str]:
    """`mounts`: host path -> container path, all read-only."""
    args = ["docker", "run", "--rm", "--read-only", "--user", "1000:1000", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--pids-limit", "512", "--memory", "4g",
            "--tmpfs", "/home/claude:uid=1000,gid=1000", "--tmpfs", "/tmp:uid=1000,gid=1000",
            "--tmpfs", "/w/cwd:uid=1000,gid=1000", "-w", "/w/cwd", "-e", "HOME=/home/claude", "-e", credential_name]
    for host, inside in mounts.items():
        args += ["-v", f"{host}:{inside}:ro"]
    return args + [image]


def classify(returncode: int, stdout: str) -> Outcome:
    """The S4 table. `subtype` is `success` even when the API failed, so it is never used alone."""
    try:
        d = json.loads(stdout)
    except ValueError:
        return Outcome("no_output" if returncode in (0, 1) else "unknown", detail=f"exit {returncode}, no JSON")
    if not isinstance(d, dict):
        return Outcome("unknown", detail="result is not an object")
    usage = {"turns": d.get("num_turns") if isinstance(d.get("num_turns"), int) else None,
             "cost_usd": d.get("total_cost_usd") if isinstance(d.get("total_cost_usd"), (int, float)) else None}
    status, subtype, err = d.get("api_error_status"), d.get("subtype"), d.get("api_error")
    etype = str(d.get("api_error_type") or "")
    if err == "no_credential":
        return Outcome("credential_missing", usage=usage)
    if status == 401 or etype == "authentication_error":
        return Outcome("credential_rejected", usage=usage)
    if status == 404 or etype == "not_found_error":
        return Outcome("model_unavailable", usage=usage)
    if subtype == "error_max_budget_usd":
        return Outcome("budget_exceeded", usage=usage)
    if subtype == "error_max_turns":
        return Outcome("turns_exceeded", usage=usage)
    if status == 429:
        return Outcome("limit_reached", usage=usage)
    if isinstance(status, int) and (500 <= status < 600):
        return Outcome("transient", usage=usage, detail=f"HTTP {status}")
    if d.get("is_error") is False and isinstance(d.get("structured_output"), dict):
        return Outcome("ok", output=d["structured_output"], usage=usage)
    if d.get("is_error") is False and returncode in (0, 1):
        return Outcome("no_output", usage=usage)
    return Outcome("unknown", usage=usage, detail=str(d.get("terminal_reason") or subtype or "")[:200])


def default_runner(argv: list[str], env: dict) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    return proc.returncode, proc.stdout, proc.stderr


def diagnostic(stderr: str, credential: str) -> str:
    """A short, safe line from stderr for the log: the CLI's own error, never model text (the model's
    output goes to stdout). Dropped entirely if it holds the credential."""
    if credential and scan_credential(stderr, credential):
        return "[stderr withheld: it contained the credential]"
    line = next((ln.strip() for ln in stderr.splitlines() if ln.strip()), "")
    return "".join(ch for ch in line if ch.isprintable())[:300]


def run(argv: list[str], env: dict, credential: str, schema_errors, runner=default_runner, sleep=time.sleep) -> Outcome:
    """Run with the §10 retry rules: no output or a schema-invalid result 1 retry, transient errors 2
    retries with backoff; everything else is final. Output containing the credential is discarded."""
    retries = {"no_output": 1, "invalid": 1, "transient": 2}
    used: dict[str, int] = {}
    total = {"turns": 0, "cost_usd": 0.0, "attempts": 0}
    while True:
        code, stdout, stderr = runner(argv, env)
        total["attempts"] += 1
        if credential and scan_credential(stdout, credential):
            return Outcome("credential_leak", usage=total, detail="output contained the credential; discarded")
        out = classify(code, stdout)
        if out.cls != "ok" and not out.detail:
            out.detail = diagnostic(stderr, credential)
        elif out.cls != "ok":
            out.detail = (out.detail + "; " + diagnostic(stderr, credential)).strip("; ")
        total["turns"] += out.usage.get("turns") or 0
        total["cost_usd"] += out.usage.get("cost_usd") or 0.0
        out.usage = total
        key = out.cls
        if out.cls == "ok":
            errors = schema_errors(out.output)
            if not errors:
                return out
            out = Outcome("invalid", usage=total, detail="; ".join(errors[:3])[:300])
            key = "invalid"
        if used.get(key, 0) >= retries.get(key, 0):
            return out
        used[key] = used.get(key, 0) + 1
        if key == "transient":
            sleep(15 * used[key])


def result(outcome: Outcome) -> dict:
    """The JSON a model job uploads; `build()` reads `status` and `output`."""
    if outcome.cls == "ok":
        return {"status": "ok", "output": outcome.output, "usage": outcome.usage}
    return {"status": "failed", "failure": {"class": outcome.cls, "detail": outcome.detail}, "usage": outcome.usage}
