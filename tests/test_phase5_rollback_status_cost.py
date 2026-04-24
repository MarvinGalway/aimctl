from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from aim_toolkit.commands.rollback_cmd import RollbackOptions, run as rollback_run
from aim_toolkit.commands.status_cmd import StatusOptions, run as status_run
from aim_toolkit.commands.cost_cmd import CostOptions, run as cost_run
from aim_toolkit.errors import WorktreeMissingError
from aim_toolkit.exit_codes import ExitCode


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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
    return tmp_path


def _commit_file(repo: Path, rel: str, content: str = "x") -> None:
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", rel], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", f"add {rel}"],
        check=True,
    )


def _create_worktree(repo: Path, phase: int = 1) -> Path:
    parent = repo.parent / f"{repo.name}.aim"
    wt = parent / f"phase-{phase}"
    branch = f"aim/phase-{phase}"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", str(wt), "-b", branch, "main"],
        check=True, capture_output=True,
    )
    return wt


def _write_phase_state(wt: Path, phase: int, content: str) -> None:
    p = wt / ".ai" / f"phase-{phase}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _write_costs(repo: Path, costs: list[dict]) -> None:
    p = repo / ".ai" / "costs.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(c) for c in costs]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ===================================================================
# Phase-rollback tests
# ===================================================================


def test_rollback_removes_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    wt = _create_worktree(repo, 1)
    assert wt.exists()

    rc = rollback_run(RollbackOptions(phase=1, cwd=repo))
    assert rc == ExitCode.SUCCESS
    assert not wt.exists()


def test_rollback_with_delete_branch(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _create_worktree(repo, 1)

    rc = rollback_run(RollbackOptions(phase=1, delete_branch=True, cwd=repo))
    assert rc == ExitCode.SUCCESS

    result = subprocess.run(
        ["git", "-C", str(repo), "branch", "--list", "aim/phase-1"],
        capture_output=True, text=True,
    )
    assert result.stdout.strip() == ""


def test_rollback_missing_worktree_raises_error(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")

    with pytest.raises(WorktreeMissingError):
        rollback_run(RollbackOptions(phase=1, cwd=repo))


def test_rollback_missing_with_cleanup_ok(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")

    rc = rollback_run(RollbackOptions(phase=1, cleanup=True, cwd=repo))
    assert rc == ExitCode.SUCCESS


def test_rollback_nothing_to_do(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")

    with pytest.raises(WorktreeMissingError):
        rollback_run(RollbackOptions(phase=1, cwd=repo))


# ===================================================================
# Status tests
# ===================================================================


def test_status_no_phases(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")

    rc = status_run(StatusOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "No phases found" in captured.out


def test_status_shows_worktree_phase(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    wt = _create_worktree(repo, 1)

    rc = status_run(StatusOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "aim/phase-1" in captured.out
    assert str(wt) in captured.out


def test_status_approval_state(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    wt = _create_worktree(repo, 1)
    _write_phase_state(wt, 1, "# Phase 1\n\n## Validation Attempt\nAIM_PHASE_APPROVED: phase-1\n")

    rc = status_run(StatusOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "APPROVED" in captured.out


def test_status_gaps_state(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    wt = _create_worktree(repo, 1)
    _write_phase_state(wt, 1, "# Phase 1\n\n## Gap Report\nStuff\n")

    rc = status_run(StatusOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "GAPS" in captured.out


def test_status_json_output(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _create_worktree(repo, 1)

    rc = status_run(StatusOptions(cwd=repo, json_output=True))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert "phases" in data
    assert "total_cost" in data
    assert data["phases"][0]["phase"] == 1


def test_status_shows_costs(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _create_worktree(repo, 1)
    _write_costs(repo, [
        {"ts": "2026-04-24T00:00:00Z", "phase": 1, "subcommand": "validate",
         "model": "deepseek/deepseek-reasoner", "input_tokens": 100, "output_tokens": 50,
         "usd": 0.0241, "correlation_id": "v-001"},
    ])

    rc = status_run(StatusOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "0.0241" in captured.out


# ===================================================================
# Cost tests
# ===================================================================


def test_cost_no_data(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")

    rc = cost_run(CostOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "No cost data found" in captured.out


def test_cost_aggregates(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _write_costs(repo, [
        {"ts": "2026-04-24T00:00:00Z", "phase": 1, "subcommand": "validate",
         "model": "deepseek/deepseek-reasoner", "input_tokens": 100, "output_tokens": 50,
         "usd": 0.0241, "correlation_id": "v-001"},
        {"ts": "2026-04-24T01:00:00Z", "phase": 1, "subcommand": "validate",
         "model": "deepseek/deepseek-reasoner", "input_tokens": 200, "output_tokens": 100,
         "usd": 0.0482, "correlation_id": "v-002"},
        {"ts": "2026-04-24T02:00:00Z", "phase": 2, "subcommand": "init",
         "model": "deepseek/deepseek-chat", "input_tokens": 50, "output_tokens": 30,
         "usd": 0.0050, "correlation_id": "i-001"},
    ])

    rc = cost_run(CostOptions(cwd=repo))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "deepseek/deepseek-reasoner" in captured.out
    assert "deepseek/deepseek-chat" in captured.out
    assert "0.0773" in captured.out  # total = 0.0241 + 0.0482 + 0.0050


def test_cost_phase_filter(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _write_costs(repo, [
        {"ts": "2026-04-24T00:00:00Z", "phase": 1, "subcommand": "validate",
         "model": "deepseek/deepseek-reasoner", "input_tokens": 100, "output_tokens": 50,
         "usd": 0.0241, "correlation_id": "v-001"},
        {"ts": "2026-04-24T02:00:00Z", "phase": 2, "subcommand": "init",
         "model": "deepseek/deepseek-chat", "input_tokens": 50, "output_tokens": 30,
         "usd": 0.0050, "correlation_id": "i-001"},
    ])

    rc = cost_run(CostOptions(cwd=repo, phase=1))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "0.0241" in captured.out
    assert "0.0050" not in captured.out


def test_cost_since_filter(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _write_costs(repo, [
        {"ts": "2026-04-01T00:00:00Z", "phase": 1, "subcommand": "validate",
         "model": "deepseek/deepseek-reasoner", "input_tokens": 100, "output_tokens": 50,
         "usd": 0.0241, "correlation_id": "v-001"},
        {"ts": "2026-04-15T00:00:00Z", "phase": 2, "subcommand": "init",
         "model": "deepseek/deepseek-chat", "input_tokens": 50, "output_tokens": 30,
         "usd": 0.0050, "correlation_id": "i-001"},
    ])

    rc = cost_run(CostOptions(cwd=repo, since="2026-04-10"))
    assert rc == ExitCode.SUCCESS
    captured = capsys.readouterr()
    assert "0.0241" not in captured.out
    assert "0.0050" in captured.out


def test_cost_invalid_since(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _write_costs(repo, [{"ts": "2026-04-01T00:00:00Z", "phase": 1, "subcommand": "validate",
                         "model": "m", "input_tokens": 0, "output_tokens": 0,
                         "usd": 0.0, "correlation_id": "x"}])

    rc = cost_run(CostOptions(cwd=repo, since="not-a-date"))
    assert rc == ExitCode.BAD_ARGS


# ===================================================================
# CLI integration tests via dispatcher
# ===================================================================


def test_rollback_bad_phase_via_cli() -> None:
    from aim_toolkit.cli import main
    import sys
    try:
        main(["phase-rollback", "abc"])
    except SystemExit as e:
        assert e.code == int(ExitCode.BAD_ARGS)


def test_rollback_complete_via_cli(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit_file(repo, "README.md")
    _create_worktree(repo, 1)
    from aim_toolkit.cli import main
    rc = main(["phase-rollback", "1", "--delete-branch", "--cleanup"])
    assert rc == int(ExitCode.SUCCESS)
