from __future__ import annotations

import subprocess
from pathlib import Path

from .errors import GitError, NotInGitRepoError


def find_git_repo_root(start: Path) -> Path:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(start),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git executable not found on PATH") from exc

    if result.returncode != 0:
        raise NotInGitRepoError(
            f"Not inside a git repository (cwd={start}). Run `git init` first."
        )
    return Path(result.stdout.strip())


def ensure_gitignore_entry(repo_root: Path, entries: list[str]) -> None:
    gi = repo_root / ".gitignore"
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    existing_set = set(line.strip() for line in existing)
    added = [e for e in entries if e.strip() not in existing_set]
    if not added:
        return
    with open(gi, "a", encoding="utf-8") as fh:
        if existing and not (existing[-1] == ""):
            fh.write("\n")
        for entry in added:
            fh.write(f"{entry}\n")
