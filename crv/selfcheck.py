"""CI contract check: the pinned CLI, in the reviewer container, accepts the exact arguments every
profile's `assess` and `confirm` jobs send. It runs with no credential, so no model is called: the
expected answer is the CLI's "no credential" error, which it gives only after parsing every flag and
the JSON schema. Added after the first real run failed on a schema the CLI rejected.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from crv import claude, config as config_mod
from crv.review import SCHEMA_DIR

JOBS = {"assess": "candidates.schema.json", "confirm": "confirmed.schema.json"}
MOUNTS = ("/w/head", "/w/base", "/w/context")


def main() -> int:
    cfg = config_mod.load()
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        dirs = {m: Path(tmp) / m.strip("/").replace("/", "-") for m in MOUNTS}
        for d in dirs.values():
            d.mkdir()
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp")}
        for name, prof in cfg["profiles"].items():
            for kind, schema_file in JOBS.items():
                schema = json.loads((SCHEMA_DIR / schema_file).read_text(encoding="utf-8"))
                argv = claude.docker_args({str(dirs[m]): m for m in MOUNTS}, "CLAUDE_CODE_OAUTH_TOKEN") + \
                    claude.cli_args("Self-check only.", schema, prof[kind], list(MOUNTS))
                code, stdout, stderr = claude.default_runner(argv, env)
                cls = claude.classify(code, stdout).cls
                ok = cls == "credential_missing"
                failures += not ok
                print(f"{name}/{kind}: {cls}" + ("" if ok else f" ({claude.diagnostic(stderr, '')})"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
