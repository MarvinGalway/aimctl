from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import load_config
from ..correlation import CorrelationLogger, new_correlation_id
from ..errors import (
    AimError,
    BadArgumentsError,
    GitError,
    MissingFileError,
    WorktreeExistsError,
)
from ..exit_codes import ExitCode
from ..git_utils import (
    add_worktree,
    branch_exists,
    delete_branch,
    find_git_repo_root,
    list_worktree_paths,
    remove_worktree,
)


@dataclass
class PhaseStartOptions:
    phase: int
    base: str | None = None
    no_aider: bool = False
    quiet: bool = False
    debug: bool = False
    config_path: Path | None = None
    cwd: Path | None = None


@dataclass(frozen=True)
class WorktreePaths:
    repo_root: Path
    parent_dir: Path
    worktree_path: Path
    branch: str
    template_source: Path
    template_dest: Path


@dataclass(frozen=True)
class AiderInvocation:
    argv: list[str]
    cwd: Path


AiderLauncher = Callable[[AiderInvocation], int]


def compute_worktree_paths(
    repo_root: Path,
    phase: int,
    *,
    worktree_parent_override: str | None = None,
) -> WorktreePaths:
    if worktree_parent_override:
        parent_dir = Path(worktree_parent_override)
        if not parent_dir.is_absolute():
            parent_dir = (repo_root / parent_dir).resolve()
    else:
        parent_dir = repo_root.parent / f"{repo_root.name}.aim"
    worktree_path = parent_dir / f"phase-{phase}"
    branch = f"aim/phase-{phase}"
    template_source = repo_root / ".ai-templates" / f"phase-{phase}.md"
    template_dest = worktree_path / ".ai" / f"phase-{phase}.md"
    return WorktreePaths(
        repo_root=repo_root,
        parent_dir=parent_dir,
        worktree_path=worktree_path,
        branch=branch,
        template_source=template_source,
        template_dest=template_dest,
    )


def validate_phase_number(raw: object) -> int:
    if isinstance(raw, bool):
        raise BadArgumentsError(f"phase must be a positive integer, got {raw!r}")
    if isinstance(raw, int):
        if raw < 1:
            raise BadArgumentsError(f"phase must be a positive integer, got {raw}")
        return raw
    if isinstance(raw, str):
        if not raw.isdigit():
            raise BadArgumentsError(
                f"phase must be a positive integer, got {raw!r}"
            )
        value = int(raw)
        if value < 1:
            raise BadArgumentsError(f"phase must be a positive integer, got {raw}")
        return value
    raise BadArgumentsError(f"phase must be a positive integer, got {raw!r}")


def build_aider_invocation(
    paths: WorktreePaths,
    *,
    implementation_model: str,
    requirements_path: Path,
    agent_md_path: Path,
) -> AiderInvocation:
    phase_num = int(paths.branch.rsplit("-", 1)[-1])
    argv = [
        "aider",
        "--model", implementation_model,
        "--read", str(requirements_path),
        "--read", str(agent_md_path),
        "--read", str(paths.template_dest),
        "--message",
        f"Start Phase {phase_num}. Follow AIM. Begin with Step 0 Sentinel.",
    ]
    return AiderInvocation(argv=argv, cwd=paths.worktree_path)


def run(
    options: PhaseStartOptions,
    *,
    aider_launcher: AiderLauncher | None = None,
) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    phase = validate_phase_number(options.phase)

    correlation_id = new_correlation_id("phase-start")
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
    base_branch = options.base or config.main_branch

    paths = compute_worktree_paths(
        repo_root, phase, worktree_parent_override=config.worktree_parent
    )

    if not paths.template_source.exists():
        raise MissingFileError(
            f"Template {paths.template_source} not found. Run `aim init` first."
        )

    if paths.worktree_path.exists() or paths.worktree_path in list_worktree_paths(repo_root):
        raise WorktreeExistsError(
            f"Worktree {paths.worktree_path} already exists. "
            f"Run `aim phase-rollback {phase}` to discard it."
        )
    if branch_exists(repo_root, paths.branch):
        raise WorktreeExistsError(
            f"Branch {paths.branch} already exists. "
            f"Run `aim phase-rollback {phase} --delete-branch` to discard it."
        )

    logger.info(
        f"creating worktree {paths.worktree_path} on branch {paths.branch} from {base_branch}"
    )

    add_worktree(repo_root, paths.worktree_path, paths.branch, base_branch)

    try:
        _copy_template(paths.template_source, paths.template_dest)
        logger.info(f"copied template to {paths.template_dest}")
    except BaseException:
        _cleanup_partial_worktree(repo_root, paths, logger)
        raise

    if options.no_aider:
        logger.info("skipping aider launch (--no-aider)")
        return ExitCode.SUCCESS

    launcher = aider_launcher or _default_aider_launcher
    inv = build_aider_invocation(
        paths,
        implementation_model=config.model_implementation,
        requirements_path=repo_root / config.requirements_path,
        agent_md_path=repo_root / config.agent_md_path,
    )
    logger.info(f"launching aider in {inv.cwd}")
    rc = launcher(inv)
    if rc != 0:
        logger.warn(f"aider exited with {rc}; worktree preserved for inspection")
    return ExitCode.SUCCESS


def _copy_template(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def _default_aider_launcher(inv: AiderInvocation) -> int:
    if shutil.which("aider") is None:
        raise AimError(
            "aider is not installed on PATH. Install with `pip install aider-chat` "
            "or re-run with --no-aider.",
            exit_code=ExitCode.MISSING_FILE,
        )
    result = subprocess.run(inv.argv, cwd=str(inv.cwd), check=False)
    return result.returncode


def _cleanup_partial_worktree(
    repo_root: Path, paths: WorktreePaths, logger: CorrelationLogger
) -> None:
    try:
        if paths.worktree_path.exists():
            remove_worktree(repo_root, paths.worktree_path, force=True)
    except GitError as exc:
        logger.warn(f"cleanup: worktree remove failed: {exc}")
    try:
        if branch_exists(repo_root, paths.branch):
            delete_branch(repo_root, paths.branch, force=True)
    except GitError as exc:
        logger.warn(f"cleanup: branch delete failed: {exc}")
