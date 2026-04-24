from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from aim_toolkit.cli import main as cli_main
from aim_toolkit.commands.phase_merge_cmd import (
    MergeOptions,
    check_worktree_clean,
    check_approval_marker,
    check_tests_pass,
    check_merge_conflicts,
    run_merge,
    run as merge_run,
)
from aim_toolkit.errors import AimError, GitError, MissingFileError, NotInGitRepoError
from aim_toolkit.exit_codes import ExitCode


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _init_repo_with_phase(
    tmp_path: Path, phase: int = 1, approved: bool = True
) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.name", "Test"],
        check=True,
    )
    # initial commit on main
    (tmp_path / "README.md").write_text("# repo", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(tmp_path), "add", "."], check=True
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "-m", "initial commit"],
        check=True, capture_output=True,
    )

    parent = tmp_path.parent / f"{tmp_path.name}.aim"
    wt_path = parent / f"phase-{phase}"
    branch = f"aim/phase-{phase}"

    subprocess.run(
        ["git", "-C", str(tmp_path), "worktree", "add", str(wt_path), "-b", branch, "main"],
        check=True, capture_output=True,
    )

    phase_md_dir = wt_path / ".ai"
    phase_md_dir.mkdir(parents=True, exist_ok=True)
    phase_md = phase_md_dir / f"phase-{phase}.md"
    content = f"# Phase {phase} — Test Title\n\nSome content\n"
    if approved:
        content += (
            f"\n\n## Validation Attempt — 2026-04-23T14:30:00Z\n\n"
            f"AIM_PHASE_APPROVED: phase-{phase}\n\nOther text\n"
        )
    else:
        content += (
            f"\n\n## Validation Attempt — 2026-04-23T14:30:00Z\n\n"
            f"Some gap report text\n\n"
        )
    phase_md.write_text(content, encoding="utf-8")

    # Commit the phase state files in the worktree
    subprocess.run(
        ["git", "-C", str(wt_path), "add", "."], check=True, capture_output=True
    )
    subprocess.run(
        ["git", "-C", str(wt_path), "commit", "-m", f"Phase {phase} state"],
        check=True, capture_output=True,
    )

    return tmp_path


def _create_todo_md(repo_root: Path) -> Path:
    todo = repo_root / ".ai" / "TODO.md"
    todo.parent.mkdir(parents=True, exist_ok=True)
    todo.write_text(
        "# AIM TODO\n\n## Phase 1: Test Title\n- [ ] Not started\n",
        encoding="utf-8",
    )
    return todo


# ---------------------------------------------------------------------------
# Guard: check_worktree_clean
# ---------------------------------------------------------------------------


class TestCheckWorktreeClean:
    def test_returns_true_when_clean(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        assert check_worktree_clean(wt) is True

    def test_raises_on_uncommitted_changes(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        (wt / "dirty.txt").write_text("change", encoding="utf-8")
        with pytest.raises(AimError) as exc:
            check_worktree_clean(wt)
        assert exc.value.exit_code == ExitCode.MERGE_GATE_UNCOMMITTED

    def test_raises_on_missing_worktree(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        missing = tmp_path / "nonexistent"
        with pytest.raises(AimError) as exc:
            check_worktree_clean(missing)
        assert exc.value.exit_code == ExitCode.WORKTREE_MISSING


# ---------------------------------------------------------------------------
# Guard: check_approval_marker
# ---------------------------------------------------------------------------


class TestCheckApprovalMarker:
    def test_returns_true_when_marker_present(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        phase_md = parent / "phase-1" / ".ai" / "phase-1.md"
        assert check_approval_marker(phase_md, 1) is True

    def test_raises_when_marker_missing(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path, approved=False)
        parent = repo.parent / f"{repo.name}.aim"
        phase_md = parent / "phase-1" / ".ai" / "phase-1.md"
        with pytest.raises(AimError) as exc:
            check_approval_marker(phase_md, 1)
        assert exc.value.exit_code == ExitCode.MERGE_GATE_NO_APPROVAL

    def test_raises_when_file_missing(self, tmp_path: Path) -> None:
        missing = tmp_path / "does-not-exist.md"
        with pytest.raises(MissingFileError):
            check_approval_marker(missing, 1)


# ---------------------------------------------------------------------------
# Guard: check_tests_pass
# ---------------------------------------------------------------------------


class TestCheckTestsPass:
    def test_returns_true_when_tests_pass(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        assert check_tests_pass(wt, "true") is True

    def test_raises_when_tests_fail(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        with pytest.raises(AimError) as exc:
            check_tests_pass(wt, "false")
        assert exc.value.exit_code == ExitCode.MERGE_GATE_TESTS_FAILED


# ---------------------------------------------------------------------------
# Guard: check_merge_conflicts
# ---------------------------------------------------------------------------


class TestCheckMergeConflicts:
    def test_returns_true_with_no_conflicts(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        rc = check_merge_conflicts(repo, wt, f"aim/phase-1", base="main")
        assert rc is True

    def test_raises_on_conflicts(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"

        # create divergent commit on main
        (repo / "conflict.txt").write_text("main content", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(repo), "add", "."], check=True
        )
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", "main change"],
            check=True, capture_output=True,
        )

        # create divergent commit on phase branch
        (wt / "conflict.txt").write_text("branch content", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(wt), "add", "."], check=True
        )
        subprocess.run(
            ["git", "-C", str(wt), "commit", "-m", "branch change"],
            check=True, capture_output=True,
        )

        with pytest.raises(AimError) as exc:
            check_merge_conflicts(repo, wt, f"aim/phase-1")
        assert exc.value.exit_code == ExitCode.MERGE_GATE_CONFLICTS


# ---------------------------------------------------------------------------
# run_merge
# ---------------------------------------------------------------------------


class TestRunMerge:
    def test_returns_sha_and_title(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        phase_md = wt / ".ai" / "phase-1.md"
        sha, title = run_merge(repo, "aim/phase-1", phase_md)
        assert sha
        assert "Test Title" in title

    def test_raises_when_merge_fails(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        parent = repo.parent / f"{repo.name}.aim"
        phase_md = parent / "phase-1" / ".ai" / "phase-1.md"
        # use a non-existent branch
        with pytest.raises(GitError):
            run_merge(repo, "aim/phase-999", phase_md)


# ---------------------------------------------------------------------------
# run() integration
# ---------------------------------------------------------------------------


class TestMergeRun:
    def test_raises_outside_repo(self, tmp_path: Path) -> None:
        with pytest.raises(NotInGitRepoError):
            merge_run(MergeOptions(phase=1, cwd=tmp_path))

    def test_happy_path(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        _create_todo_md(repo)
        parent = repo.parent / f"{repo.name}.aim"
        wt = parent / "phase-1"
        phase_md = wt / ".ai" / "phase-1.md"

        ec = merge_run(
            MergeOptions(phase=1, cwd=repo),
        )
        assert ec == ExitCode.SUCCESS

    def test_raises_when_worktree_missing(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        opts = MergeOptions(phase=99, cwd=repo)
        with pytest.raises(AimError) as exc:
            merge_run(opts)
        assert exc.value.exit_code == ExitCode.WORKTREE_MISSING


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------


class TestCliPhaseMerge:
    def test_rejects_non_numeric_phase(self) -> None:
        rc = cli_main(["phase-merge", "abc"])
        assert rc == 2

    def test_rejects_negative_phase(self) -> None:
        rc = cli_main(["phase-merge", "-1"])
        assert rc == 2

    def test_accepts_keep_branch_flag(self, tmp_path: Path) -> None:
        repo = _init_repo_with_phase(tmp_path)
        _create_todo_md(repo)
        rc = cli_main(["phase-merge", "1", "--keep-branch"])
        assert rc in (3, 4, 11, 12, 13, 14, 15, 30, 41)
