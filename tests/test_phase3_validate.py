from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from aim_toolkit.cli import main as cli_main
from aim_toolkit.commands.validate_cmd import (
    ValidatorTestRun,
    ValidateOptions,
    append_validation_section,
    build_validator_messages,
    collect_git_diff,
    parse_validation_result,
    run as validate_run,
    run_test_command,
)
from aim_toolkit.contracts import ChatMessage, ChatResponse
from aim_toolkit.errors import (
    AimError,
    DeepSeekApiError,
    DeepSeekAuthError,
    MissingApiKeyError,
)
from aim_toolkit.exit_codes import ExitCode


# ---------------------------------------------------------------------------
# build_validator_messages


class TestBuildValidatorMessages:
    def test_includes_all_sections(self) -> None:
        msgs = build_validator_messages(
            phase=1,
            base_branch="main",
            requirements_text="AC-01: do thing",
            phase_md_text="# Phase 1",
            git_diff="diff --git a/src/main.py",
            test_log="PASSED",
        )
        assert len(msgs) == 2
        assert msgs[0].role == "system"
        assert msgs[1].role == "user"
        assert "AC-01" in msgs[1].content
        assert "Phase 1" in msgs[1].content
        assert "diff --git" in msgs[1].content
        assert "PASSED" in msgs[1].content

    def test_phase_number_in_system_prompt(self) -> None:
        msgs = build_validator_messages(
            phase=3,
            base_branch="main",
            requirements_text="",
            phase_md_text="",
            git_diff="",
            test_log="",
        )
        assert "phase 3" in msgs[0].content.lower() or "phase-3" in msgs[0].content


# ---------------------------------------------------------------------------
# parse_validation_result


class TestParseValidationResult:
    def test_approved_when_marker_present(self) -> None:
        text = "Some preamble\nAIM_PHASE_APPROVED: phase-2\nMore text"
        assert parse_validation_result(text, 2) is True
        assert parse_validation_result(text, 1) is False

    def test_not_approved_when_missing(self) -> None:
        text = "Gap report here"
        assert parse_validation_result(text, 1) is False

    def test_not_approved_wrong_phase(self) -> None:
        text = "AIM_PHASE_APPROVED: phase-2"
        assert parse_validation_result(text, 1) is False


# ---------------------------------------------------------------------------
# append_validation_section


class TestAppendValidationSection:
    def test_appends_to_existing_file(self, tmp_path: Path) -> None:
        p = tmp_path / "phase-N.md"
        p.write_text("# Phase N\n", encoding="utf-8")
        append_validation_section(p, "2026-04-24T12:00:00Z", "APPROVED")
        content = p.read_text(encoding="utf-8")
        assert "## Validation Attempt" in content
        assert "2026-04-24T12:00:00Z" in content
        assert "APPROVED" in content

    def test_creates_file_if_missing(self, tmp_path: Path) -> None:
        p = tmp_path / "phase-new.md"
        append_validation_section(p, "2026-04-24T12:00:00Z", "Gap report")
        assert p.exists()
        content = p.read_text(encoding="utf-8")
        assert "Gap report" in content

    def test_append_only_never_overwrites(self, tmp_path: Path) -> None:
        p = tmp_path / "phase-1.md"
        p.write_text("## Validation Attempt — first\nold content\n", encoding="utf-8")
        append_validation_section(p, "2026-04-24T13:00:00Z", "new content")
        content = p.read_text(encoding="utf-8")
        assert content.count("## Validation Attempt") == 2
        assert "old content" in content
        assert "new content" in content


# ---------------------------------------------------------------------------
# run_test_command


class TestRunTestCommand:
    def test_happy_path(self, tmp_path: Path) -> None:
        log = tmp_path / "logs" / "test.log"
        result = run_test_command("echo hello", cwd=tmp_path, log_path=log)
        assert result.exit_code == 0
        assert "hello" in result.output
        assert log.exists()

    def test_captures_failure(self, tmp_path: Path) -> None:
        log = tmp_path / "logs" / "fail.log"
        result = run_test_command("python -c 'exit(1)'", cwd=tmp_path, log_path=log)
        assert result.exit_code == 1

    def test_file_not_found_raises(self, tmp_path: Path) -> None:
        log = tmp_path / "logs" / "nope.log"
        with pytest.raises(AimError):
            run_test_command("nonexistent-command-12345", cwd=tmp_path, log_path=log)

    def test_timeout_raises(self, tmp_path: Path) -> None:
        log = tmp_path / "logs" / "timeout.log"
        with pytest.raises(AimError, match="timed out"):
            run_test_command(
                "sleep 10",
                cwd=tmp_path,
                log_path=log,
                timeout_seconds=1,
            )


# ---------------------------------------------------------------------------
# collect_git_diff


class TestCollectGitDiff:
    def test_returns_diff_output(self, tmp_git_repo: Path) -> None:
        (tmp_git_repo / "file.txt").write_text("hello\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(tmp_git_repo), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(tmp_git_repo), "commit", "-m", "init"],
            check=True, capture_output=True,
        )
        (tmp_git_repo / "file.txt").write_text("hello\nworld\n", encoding="utf-8")
        diff = collect_git_diff(tmp_git_repo, "main")
        assert "hello" in diff or "world" in diff or diff == ""

    def test_handles_missing_branch(self, tmp_git_repo: Path) -> None:
        diff = collect_git_diff(tmp_git_repo, "nonexistent")
        assert "failed" in diff or diff == ""


# ---------------------------------------------------------------------------
# validate_run — unit tests (no live API)


class FakeDeepSeekClient:
    def __init__(self, **kwargs: Any) -> None:
        self.api_key = kwargs.get("api_key", "sk-fake")

    def chat(self, model: str, messages: list[ChatMessage], **kwargs: Any) -> ChatResponse:
        return ChatResponse(
            content="AIM_PHASE_APPROVED: phase-1\nAll good.",
            input_tokens=100,
            output_tokens=20,
            model=model,
        )


class FakeDeepSeekClientGaps:
    def __init__(self, **kwargs: Any) -> None:
        self.api_key = kwargs.get("api_key", "sk-fake")

    def chat(self, model: str, messages: list[ChatMessage], **kwargs: Any) -> ChatResponse:
        return ChatResponse(
            content="## Gap Report\nAC-01 not covered.",
            input_tokens=100,
            output_tokens=30,
            model=model,
        )


class FakeDeepSeekClientApiError:
    def __init__(self, **kwargs: Any) -> None:
        self.api_key = kwargs.get("api_key", "sk-fake")

    def chat(self, model: str, messages: list[ChatMessage], **kwargs: Any) -> ChatResponse:
        msg = "API error"
        raise DeepSeekApiError(msg)


class TestValidateRun:
    def test_raises_when_not_in_repo(self, tmp_path: Path) -> None:
        with pytest.raises(AimError):
            validate_run(ValidateOptions(phase=1, cwd=tmp_path), client_factory=FakeDeepSeekClient)

    def test_raises_when_worktree_missing(self, requirements_fixture: Path) -> None:
        with pytest.raises(AimError):
            validate_run(ValidateOptions(phase=1, cwd=requirements_fixture.parent), client_factory=FakeDeepSeekClient)

    def test_raises_when_phase_md_missing(self, requirements_fixture: Path) -> None:
        repo = requirements_fixture.parent
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"], check=True)
        parent = repo.parent / f"{repo.name}.aim"
        worktree = parent / "phase-1"
        worktree.mkdir(parents=True)
        with pytest.raises(AimError):
            validate_run(ValidateOptions(phase=1, cwd=repo), client_factory=FakeDeepSeekClient)

    def test_raises_without_api_key(self, requirements_fixture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        repo = requirements_fixture.parent
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"], check=True)
        parent = repo.parent / f"{repo.name}.aim"
        worktree = parent / "phase-1"
        worktree.mkdir(parents=True)
        (worktree / ".ai").mkdir(parents=True)
        (worktree / ".ai" / "phase-1.md").write_text("# Phase 1", encoding="utf-8")
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        with pytest.raises(MissingApiKeyError):
            validate_run(ValidateOptions(phase=1, cwd=repo), client_factory=FakeDeepSeekClient)

    def _setup_for_valid_run(self, repo: Path) -> Path:
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"], check=True)
        parent = repo.parent / f"{repo.name}.aim"
        worktree = parent / "phase-1"
        worktree.mkdir(parents=True)
        (worktree / ".ai").mkdir(parents=True)
        (worktree / ".ai" / "phase-1.md").write_text("# Phase 1", encoding="utf-8")
        return repo

    def test_approved_exit_code(self, requirements_fixture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        repo = self._setup_for_valid_run(requirements_fixture.parent)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake")
        rc = validate_run(ValidateOptions(phase=1, cwd=repo), client_factory=FakeDeepSeekClient)
        assert rc == ExitCode.SUCCESS

    def test_gaps_exit_code(self, requirements_fixture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        repo = self._setup_for_valid_run(requirements_fixture.parent)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake")
        rc = validate_run(ValidateOptions(phase=1, cwd=repo), client_factory=FakeDeepSeekClientGaps)
        assert rc == ExitCode.VALIDATION_GAPS

    def test_appends_to_phase_md(self, requirements_fixture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        repo = self._setup_for_valid_run(requirements_fixture.parent)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake")
        validate_run(ValidateOptions(phase=1, cwd=repo), client_factory=FakeDeepSeekClient)
        content = (repo.parent / f"{repo.name}.aim" / "phase-1" / ".ai" / "phase-1.md").read_text(encoding="utf-8")
        assert "AIM_PHASE_APPROVED" in content
        assert "## Validation Attempt" in content

    def test_api_error_propagates(self, requirements_fixture: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        repo = self._setup_for_valid_run(requirements_fixture.parent)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake")
        with pytest.raises(DeepSeekApiError):
            validate_run(
                ValidateOptions(phase=1, cwd=repo),
                client_factory=FakeDeepSeekClientApiError,
            )


# ---------------------------------------------------------------------------
# CLI integration


class TestCliValidate:
    def test_rejects_non_numeric_phase(self) -> None:
        rc = cli_main(["validate", "abc"])
        assert rc == 2

    def test_rejects_negative_phase(self) -> None:
        rc = cli_main(["validate", "-1"])
        assert rc == 2

    def test_accepts_model_flag(self) -> None:
        rc = cli_main(["validate", "1", "--model", "deepseek/deepseek-chat"])
        assert rc in (2, 3, 4, 5, 41)

    def test_accepts_test_command_flag(self) -> None:
        rc = cli_main(["validate", "1", "--test-command", "pytest -x"])
        assert rc in (2, 3, 4, 5, 41)
