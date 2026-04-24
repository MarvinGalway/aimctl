from __future__ import annotations

import subprocess
from pathlib import Path

from .errors import GitError, NotInGitRepoError, WorktreeExistsError  # noqa: F401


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


def branch_exists(repo_root: Path, name: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(repo_root), "show-ref", "--verify", "--quiet", f"refs/heads/{name}"],
        check=False,
    )
    return result.returncode == 0


def list_worktree_paths(repo_root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "list", "--porcelain"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise GitError(f"git worktree list failed: {result.stderr.strip()}")
    paths: list[Path] = []
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            paths.append(Path(line[len("worktree ") :].strip()))
    return paths


def add_worktree(repo_root: Path, worktree_path: Path, branch: str, base: str) -> None:
    worktree_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "git", "-C", str(repo_root),
            "worktree", "add", str(worktree_path), "-b", branch, base,
        ],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise GitError(
            f"git worktree add failed (exit {result.returncode}): {result.stderr.strip()}"
        )


def remove_worktree(repo_root: Path, worktree_path: Path, *, force: bool = True) -> None:
    argv = ["git", "-C", str(repo_root), "worktree", "remove"]
    if force:
        argv.append("--force")
    argv.append(str(worktree_path))
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise GitError(
            f"git worktree remove failed (exit {result.returncode}): {result.stderr.strip()}"
        )


def delete_branch(repo_root: Path, branch: str, *, force: bool = True) -> None:
    argv = ["git", "-C", str(repo_root), "branch", "-D" if force else "-d", branch]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise GitError(
            f"git branch delete failed (exit {result.returncode}): {result.stderr.strip()}"
        )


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
