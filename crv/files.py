"""File rules shared by gate and gather: lockfiles and Languages."""
from __future__ import annotations

from pathlib import PurePosixPath

LOCKFILES = {"Gemfile.lock", "go.sum", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json"}
LANGUAGES = {
    "ruby": ({".rb", ".rake", ".erb", ".gemspec"}, {"Gemfile", "config.ru", "Rakefile"}),
    "go": ({".go"}, {"go.mod"}),
    "typescript": ({".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}, {"package.json"}),
}


def is_lockfile(path: str) -> bool:
    name = PurePosixPath(path).name
    return name in LOCKFILES or name.startswith("bun.lock")


def language(path: str) -> str:
    p = PurePosixPath(path)
    for lang, (exts, names) in LANGUAGES.items():
        if p.suffix in exts or p.name in names:
            return lang
    if p.name.startswith("tsconfig") and p.suffix == ".json":
        return "typescript"
    return "other"
