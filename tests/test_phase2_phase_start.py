from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from aim_toolkit.cli import main as cli_main
from aim_toolkit.commands.phase_start_cmd import (
    AiderInvocation,
    PhaseStartOptions,
    WorktreePaths,
    build_aider_invocation,
    compute_worktree_paths,
    run as phase_start_run,
    validate_phase_number,
)
from aim_toolkit.errors import (
    AimError,
    BadArgumentsError,
    MissingFileError,
    NotInGitRepoError,
    WorktreeExistsError,
)
from aim_toolkit.exit_codes import ExitCode


# ---------------------------------------------------------------------------
# Helpers


def _init_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Test"],
        check=True,
    )
    (tmp_path / ".ai-templates").mkdir()
    (tmp_path / ".ai-templates" / "phase-1.md").write_text("# Phase 1", encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# compute_worktree_paths


class TestComputeWorktreePaths:
    def test_default_layout(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        wt = compute_worktree_paths(repo, 1)
        assert wt.repo_root == repo
        assert wt.worktree_path == repo.parent / f"{repo.name}.aim" / "phase-1"
        assert wt.branch == "aim/phase-1"
        assert wt.template_source == repo / ".ai-templates" / "phase-1.md"
        assert wt.template_dest == wt.worktree_path / ".ai" / "phase-1.md"

    def test_worktree_parent_override_relative(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        wt = compute_worktree_paths(repo, 2, worktree_parent_override="../custom-aim")
        assert wt.parent_dir.name == "custom-aim"
        assert wt.worktree_path.parent.name == "custom-aim"

    def test_worktree_parent_override_absolute(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        wt = compute_worktree_paths(
            repo, 3, worktree_parent_override=str(tmp_path / "my-aim")
        )
        assert wt.parent_dir == tmp_path / "my-aim"


# ---------------------------------------------------------------------------
# validate_phase_number


class TestValidatePhaseNumber:
    def test_valid_int(self) -> None:
        assert validate_phase_number(1) == 1

    def test_valid_str(self) -> None:
        assert validate_phase_number("2") == 2

    def test_zero_raises(self) -> None:
        with pytest.raises(BadArgumentsError):
            validate_phase_number(0)

    def test_negative_raises(self) -> None:
        with pytest.raises(BadArgumentsError):
            validate_phase_number(-1)

    def test_non_digit_str_raises(self) -> None:
        with pytest.raises(BadArgumentsError):
            validate_phase_number("abc")

    def test_bool_raises(self) -> None:
        with pytest.raises(BadArgumentsError):
            validate_phase_number(True)


# ---------------------------------------------------------------------------
# build_aider_invocation


class TestBuildAiderInvocation:
    def test_builds_correct_argv(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        paths = compute_worktree_paths(repo, 1)
        inv = build_aider_invocation(
            paths,
            implementation_model="deepseek/deepseek-chat",
            requirements_path=repo / "REQUIREMENTS.md",
            agent_md_path=repo / "AGENT.md",
        )
        assert inv.cwd == paths.worktree_path
        assert inv.argv[0] == "aider"
        assert "--model" in inv.argv
        assert "deepseek/deepseek-chat" in inv.argv
        assert "--read" in inv.argv
        assert str(repo / "REQUIREMENTS.md") in inv.argv
        assert str(paths.template_dest) in inv.argv


# ---------------------------------------------------------------------------
# phase_start_run


class TestPhaseStartRun:
    def test_rejects_non_positive_phase(self) -> None:
        with pytest.raises(BadArgumentsError):
            phase_start_run(PhaseStartOptions(phase=0))

    def test_raises_outside_repo(self, tmp_path: Path) -> None:
        opts = PhaseStartOptions(phase=1, cwd=tmp_path)
        with pytest.raises(NotInGitRepoError):
            phase_start_run(opts)

    def test_raises_when_template_missing(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        (repo / ".ai-templates" / "phase-1.md").unlink()
        opts = PhaseStartOptions(phase=1, cwd=repo)
        with pytest.raises(MissingFileError, match="Template"):
            phase_start_run(opts)

    def test_raises_when_worktree_exists(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        (repo / ".ai-templates" / "phase-1.md").write_text("# Phase 1", encoding="utf-8")
        parent = repo.parent / f"{repo.name}.aim"
        parent.mkdir(parents=True)
        (parent / "phase-1").mkdir()
        opts = PhaseStartOptions(phase=1, cwd=repo)
        with pytest.raises(WorktreeExistsError):
            phase_start_run(opts)


# ---------------------------------------------------------------------------
# CLI integration


class TestCliPhaseStart:
    def test_cli_rejects_non_numeric_phase(self) -> None:
        rc = cli_main(["phase-start", "abc"])
        assert rc == 2

    def test_cli_rejects_negative_phase(self) -> None:
        rc = cli_main(["phase-start", "-1"])
        assert rc == 2

    def test_cli_accepts_no_aider_flag(self) -> None:
        rc = cli_main(["phase-start", "1", "--no-aider"])
        assert rc in (2, 3, 4)

    def test_cli_accepts_base_flag(self) -> None:
        rc = cli_main(["phase-start", "1", "--base", "develop"])
        assert rc in (2, 3, 4)
