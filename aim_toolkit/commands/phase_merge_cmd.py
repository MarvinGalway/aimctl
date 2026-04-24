from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import AimError, GitError, MissingFileError, NotInGitRepoError
from ..exit_codes import ExitCode
from ..git_utils import delete_branch, find_git_repo_root, remove_worktree


@dataclass
class MergeOptions:
    phase: int
    keep_branch: bool = False
    cwd: Path | None = None
    quiet: bool = False
    debug: bool = False


TITLE_RE = re.compile(r"^# Phase \d+ — (.+)$", re.MULTILINE)


def _extract_title(phase_md_text: str) -> str:
    m = TITLE_RE.search(phase_md_text)
    return m.group(1).strip() if m else f"Phase {phase}"


def check_worktree_clean(worktree_path: Path) -> bool:
    if not worktree_path.is_dir():
        raise AimError(
            f"Worktree not found at {worktree_path}",
            exit_code=ExitCode.WORKTREE_MISSING,
        )
    result = subprocess.run(
        ["git", "-C", str(worktree_path), "status", "--porcelain"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise GitError(f"git status failed in worktree: {result.stderr.strip()}")
    if result.stdout.strip():
        raise AimError(
            f"Worktree {worktree_path} has uncommitted changes:\n{result.stdout.strip()}",
            hint="Commit or stash changes before merging.",
            exit_code=ExitCode.MERGE_GATE_UNCOMMITTED,
        )
    return True


def check_approval_marker(phase_md_path: Path, phase: int) -> bool:
    if not phase_md_path.is_file():
        raise MissingFileError(f"Phase state file not found: {phase_md_path}")
    text = phase_md_path.read_text(encoding="utf-8")
    marker = f"AIM_PHASE_APPROVED: phase-{phase}"
    if marker not in text:
        raise AimError(
            f"Phase {phase} has not been approved. "
            f"Run `aim validate {phase}` and ensure approval.",
            exit_code=ExitCode.MERGE_GATE_NO_APPROVAL,
        )
    return True


def check_tests_pass(worktree_path: Path, test_command: str) -> bool:
    result = subprocess.run(
        test_command,
        shell=True,
        capture_output=True, text=True,
        cwd=str(worktree_path),
        timeout=300,
    )
    if result.returncode != 0:
        output = (result.stdout + result.stderr)[-2000:]
        raise AimError(
            f"Tests failed in worktree {worktree_path}:\n{output}",
            hint="Fix failing tests before merging.",
            exit_code=ExitCode.MERGE_GATE_TESTS_FAILED,
        )
    return True


def check_merge_conflicts(
    repo_root: Path,
    worktree_path: Path,
    branch: str,
    *,
    base: str = "main",
) -> bool:
    result = subprocess.run(
        ["git", "-C", str(repo_root), "merge", "--no-ff", "--no-commit", branch],
        capture_output=True, text=True, check=False,
    )
    # Abort the dry-run merge regardless of outcome
    subprocess.run(
        ["git", "-C", str(repo_root), "merge", "--abort"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise AimError(
            f"Merge conflict when merging {branch} into {base}:\n{result.stderr.strip()}",
            hint="Resolve conflicts manually, or rebase the phase branch.",
            exit_code=ExitCode.MERGE_GATE_CONFLICTS,
        )
    return True


def run_merge(
    repo_root: Path,
    branch: str,
    phase_md_path: Path,
) -> tuple[str, str]:
    phase_md_text = phase_md_path.read_text(encoding="utf-8")
    title = _extract_title(phase_md_text)
    result = subprocess.run(
        [
            "git", "-C", str(repo_root),
            "merge", "--no-ff", branch,
            "-m", f"Merge Phase N: {title}",
        ],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise GitError(
            f"git merge failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    sha = result.stdout.strip() or _get_head_sha(repo_root)
    return sha, title


def _get_head_sha(repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() or "unknown"


def _detect_test_command(repo_root: Path) -> str:
    toml = repo_root / "pyproject.toml"
    cfg = repo_root / "setup.cfg"
    if toml.is_file() and "pytest" in toml.read_text(encoding="utf-8"):
        return "pytest -x"
    if cfg.is_file() and "pytest" in cfg.read_text(encoding="utf-8"):
        return "pytest -x"
    return "true"


def _update_todo(repo_root: Path, phase: int) -> None:
    todo = repo_root / ".ai" / "TODO.md"
    if not todo.exists():
        return
    text = todo.read_text(encoding="utf-8")
    # Check off the phase entry
    import re as _re
    updated = _re.sub(
        rf"(- \[ \]) Phase {phase}:",
        r"- [x] Phase \1:",
        text,
    )
    if updated != text:
        todo.write_text(updated, encoding="utf-8")


def _compute_paths(repo_root: Path, phase: int) -> tuple[Path, Path, Path, str]:
    parent = repo_root.parent / f"{repo_root.name}.aim"
    worktree_path = parent / f"phase-{phase}"
    phase_md = worktree_path / ".ai" / f"phase-{phase}.md"
    branch = f"aim/phase-{phase}"
    return parent, worktree_path, phase_md, branch


def run(options: MergeOptions) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    _, worktree_path, phase_md_path, branch = _compute_paths(repo_root, options.phase)

    # Gate 1: worktree exists and is clean
    check_worktree_clean(worktree_path)

    # Gate 2: approval marker
    check_approval_marker(phase_md_path, options.phase)

    # Gate 3: tests pass in worktree
    test_cmd = _detect_test_command(repo_root)
    check_tests_pass(worktree_path, test_cmd)

    # Gate 4: no merge conflicts
    check_merge_conflicts(repo_root, worktree_path, branch)

    # Perform the merge
    sha, title = run_merge(repo_root, branch, phase_md_path)

    # Post-merge: run tests on main
    post_merge_test_cmd = _detect_test_command(repo_root)
    post_result = subprocess.run(
        post_merge_test_cmd,
        shell=True, capture_output=True, text=True,
        cwd=str(repo_root),
        timeout=300,
    )
    if post_result.returncode != 0:
        # Rollback the merge
        subprocess.run(
            ["git", "-C", str(repo_root), "reset", "--hard", "HEAD~1"],
            capture_output=True, check=False,
        )
        raise AimError(
            "Merge succeeded but post-merge tests failed; merge was rolled back.",
            exit_code=ExitCode.POST_MERGE_TESTS_FAILED,
        )

    # Cleanup worktree
    remove_worktree(repo_root, worktree_path)

    # Delete branch unless --keep-branch
    if not options.keep_branch:
        delete_branch(repo_root, branch)

    # Update TODO.md
    _update_todo(repo_root, options.phase)

    return ExitCode.SUCCESS
