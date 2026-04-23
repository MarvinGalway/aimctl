from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from aim_toolkit.cli import main as cli_main
from aim_toolkit.commands.init_cmd import InitOptions, run as init_run
from aim_toolkit.contracts import ChatMessage, ChatResponse
from aim_toolkit.errors import MissingApiKeyError
from aim_toolkit.exit_codes import ExitCode


@dataclass
class StubClient:
    response_text: str
    input_tokens: int = 1234
    output_tokens: int = 567
    calls: list[dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        if self.calls is None:
            self.calls = []

    def chat(self, model: str, messages: list[ChatMessage], *, temperature: float | None = None) -> ChatResponse:
        self.calls.append({"model": model, "messages": messages})
        return ChatResponse(
            content=self.response_text,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            model=model,
        )


def make_factory(response_text: str, captured: list[StubClient] | None = None):
    def factory(api_key: str, logger):
        c = StubClient(response_text=response_text)
        if captured is not None:
            captured.append(c)
        return c
    return factory


def test_init_missing_api_key_raises(monkeypatch, tmp_git_repo: Path, requirements_fixture: Path) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(MissingApiKeyError):
        init_run(InitOptions(cwd=tmp_git_repo, chub_available=False))


def test_init_not_in_git_repo_exits_3(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.chdir(tmp_path)
    rc = cli_main(["init"])
    assert rc == int(ExitCode.NOT_IN_GIT)


def test_init_happy_path(monkeypatch, tmp_git_repo: Path, requirements_fixture: Path, sample_phase_response: str) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    captured: list[StubClient] = []
    rc = init_run(
        InitOptions(cwd=tmp_git_repo, chub_available=False),
        client_factory=make_factory(sample_phase_response, captured),
    )
    assert rc == ExitCode.SUCCESS

    templates = tmp_git_repo / ".ai-templates"
    assert (templates / "phase-1.md").exists()
    assert (templates / "phase-2.md").exists()
    assert (templates / "phase-3.md").exists()

    p1 = (templates / "phase-1.md").read_text(encoding="utf-8")
    assert "# Phase 1 — Core scaffold" in p1
    assert "- AC-01" in p1

    ai = tmp_git_repo / ".ai"
    assert (ai / "costs.jsonl").exists()
    cost_lines = (ai / "costs.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(cost_lines) == 1
    entry = json.loads(cost_lines[0])
    assert entry["subcommand"] == "init"
    assert entry["input_tokens"] == 1234
    assert entry["output_tokens"] == 567
    assert entry["correlation_id"].startswith("init-")

    todo = (ai / "TODO.md").read_text(encoding="utf-8")
    assert "## Phase 1 — Core scaffold" in todo
    assert "AC-01" in todo

    gi = (tmp_git_repo / ".gitignore").read_text(encoding="utf-8")
    assert ".ai/" in gi
    assert "!.ai-templates/" in gi

    assert captured[0].calls[0]["model"] == "deepseek/deepseek-chat"


def test_init_refuses_overwrite_without_force(
    monkeypatch, tmp_git_repo: Path, requirements_fixture: Path, sample_phase_response: str
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    (tmp_git_repo / ".ai-templates").mkdir()
    (tmp_git_repo / ".ai-templates" / "phase-1.md").write_text("old", encoding="utf-8")

    from aim_toolkit.errors import AimError

    with pytest.raises(AimError) as exc_info:
        init_run(
            InitOptions(cwd=tmp_git_repo, chub_available=False),
            client_factory=make_factory(sample_phase_response),
        )
    assert exc_info.value.exit_code == ExitCode.BAD_ARGS


def test_init_force_overwrites(
    monkeypatch, tmp_git_repo: Path, requirements_fixture: Path, sample_phase_response: str
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    (tmp_git_repo / ".ai-templates").mkdir()
    sentinel = "OLDCONTENT_XYZZY_SENTINEL"
    (tmp_git_repo / ".ai-templates" / "phase-1.md").write_text(sentinel, encoding="utf-8")
    rc = init_run(
        InitOptions(cwd=tmp_git_repo, force=True, chub_available=False),
        client_factory=make_factory(sample_phase_response),
    )
    assert rc == ExitCode.SUCCESS
    assert sentinel not in (tmp_git_repo / ".ai-templates" / "phase-1.md").read_text(encoding="utf-8")


def test_init_requirements_unclear_sentinel_exits_missing_file(
    monkeypatch, tmp_git_repo: Path, requirements_fixture: Path
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    sentinel = (
        "```phase\nNUMBER: 0\nTITLE: REQUIREMENTS_UNCLEAR\nGOAL: n/a\nCOVERS:\n"
        "NOTES: No ACs found.\n```\n"
    )
    from aim_toolkit.errors import AimError

    with pytest.raises(AimError) as exc_info:
        init_run(
            InitOptions(cwd=tmp_git_repo, chub_available=False),
            client_factory=make_factory(sentinel),
        )
    assert exc_info.value.exit_code == ExitCode.MISSING_FILE


def test_cli_exits_5_on_missing_api_key(monkeypatch, tmp_git_repo: Path, requirements_fixture: Path) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.chdir(tmp_git_repo)
    rc = cli_main(["init"])
    assert rc == int(ExitCode.MISSING_API_KEY)


def test_cli_exits_4_on_no_requirements(monkeypatch, tmp_git_repo: Path) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.chdir(tmp_git_repo)
    rc = cli_main(["init"])
    assert rc == int(ExitCode.MISSING_FILE)


def test_cli_bad_args_exits_2(monkeypatch, tmp_git_repo: Path) -> None:
    monkeypatch.chdir(tmp_git_repo)
    with pytest.raises(SystemExit) as exc:
        cli_main(["nosuchcommand"])
    assert exc.value.code == 2
