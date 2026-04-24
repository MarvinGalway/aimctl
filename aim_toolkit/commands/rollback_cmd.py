from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..config import load_config
from ..correlation import CorrelationLogger, new_correlation_id
from ..errors import GitError, WorktreeMissingError
from ..exit_codes import ExitCode
from ..git_utils import (
    branch_exists,
    delete_branch,
    find_git_repo_root,
    list_worktree_paths,
    remove_worktree,
)
from .phase_start_cmd import compute_worktree_paths, validate_phase_number


@dataclass
class RollbackOptions:
    phase: int
    delete_branch: bool = False
    cleanup: bool = False
    quiet: bool = False
    debug: bool = False
    config_path: Path | None = None
    cwd: Path | None = None


def run(options: RollbackOptions) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    phase = validate_phase_number(options.phase)

    correlation_id = new_correlation_id("phase-rollback")
    debug_file = (
        repo_root / ".ai" / "debug" / f"{correlation_id}.log" if options.debug else None
    )
    logger = CorrelationLogger(
        correlation_id,
        quiet=options.quiet,
        debug=options.debug,
        debug_file_path=debug_file,
    )

    config_path = options.config_path or (repo_root / ".ai" / "config.toml")
    config = load_config(config_path if config_path.exists() else None)

    paths = compute_worktree_paths(
        repo_root, phase, worktree_parent_override=config.worktree_parent
    )

    worktree_removed = False
    branch_removed = False

    if paths.worktree_path.exists() or paths.worktree_path in list_worktree_paths(repo_root):
        logger.info(f"removing worktree {paths.worktree_path}")
        remove_worktree(repo_root, paths.worktree_path, force=True)
        logger.info(f"removed worktree {paths.worktree_path}")
        print(f"Removed worktree: {paths.worktree_path}")
        worktree_removed = True
    else:
        if not options.cleanup:
            raise WorktreeMissingError(
                f"Worktree for phase {phase} not found at {paths.worktree_path}. "
                f"Use --cleanup to prune stale metadata without an existing worktree."
            )
        logger.info(f"worktree {paths.worktree_path} not found; skipping removal")

    if options.delete_branch:
        if branch_exists(repo_root, paths.branch):
            delete_branch(repo_root, paths.branch, force=True)
            logger.info(f"deleted branch {paths.branch}")
            print(f"Deleted branch: {paths.branch}")
            branch_removed = True
        else:
            logger.info(f"branch {paths.branch} not found; skipping")

    if options.cleanup:
        _prune_worktrees(repo_root, logger)
        logger.info("pruned stale worktree metadata")
        print("Pruned stale worktree metadata.")

    if not worktree_removed and not branch_removed and not options.cleanup:
        print(f"Nothing to roll back for phase {phase}.")

    return ExitCode.SUCCESS


def _prune_worktrees(repo_root: Path, logger: CorrelationLogger) -> None:
    import subprocess

    result = subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "prune"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise GitError(
            f"git worktree prune failed (exit {result.returncode}): {result.stderr.strip()}"
        )
