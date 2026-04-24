from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..api import DeepSeekClient
from ..contracts import ChatMessage, ChatResponse
from ..errors import (
    AimError,
    DeepSeekApiError,
    MissingApiKeyError,
    MissingFileError,
)
from ..exit_codes import ExitCode
from ..git_utils import find_git_repo_root
from ..requirements_io import detect_requirements_file, extract_acceptance_criteria


@dataclass
class ValidateOptions:
    phase: int
    cwd: Path = field(default_factory=lambda: Path.cwd())
    base_branch: str = "main"
    model: str = "deepseek/deepseek-chat"
    test_command: str | None = None
    quiet: bool = False
    debug: bool = False


@dataclass
class ValidatorTestRun:
    exit_code: int
    output: str


def run_test_command(
    cmd: str,
    cwd: Path,
    log_path: Path,
    timeout_seconds: int = 120,
) -> ValidatorTestRun:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            cwd=str(cwd),
            timeout=timeout_seconds,
        )
    except OSError as exc:
        raise AimError(
            f"Test command failed to execute: {cmd}",
            hint=f"Check that '{cmd.split()[0]}' is installed. ({exc})",
        )
    except subprocess.TimeoutExpired:
        raise AimError(
            f"Test command timed out after {timeout_seconds}s: {cmd}",
            hint="Increase the timeout or simplify tests.",
        )

    output = proc.stdout + proc.stderr
    log_path.write_text(output, encoding="utf-8")
    if proc.returncode == 127:
        raise AimError(
            f"Test command not found: {cmd}",
            hint=f"Check that '{cmd.split()[0]}' is installed.",
        )
    return ValidatorTestRun(exit_code=proc.returncode, output=output)


def collect_git_diff(cwd: Path, base_branch: str) -> str:
    worktree_root = find_git_repo_root(cwd) if (cwd / ".git").exists() or (cwd / ".git").is_file() else cwd
    proc = subprocess.run(
        ["git", "-C", str(worktree_root), "diff", base_branch + "...HEAD"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return f"(git diff failed: {proc.stderr.strip()})"
    return proc.stdout


def build_validator_messages(
    phase: int,
    base_branch: str,
    requirements_text: str,
    phase_md_text: str,
    git_diff: str,
    test_log: str,
) -> list[ChatMessage]:
    acs = extract_acceptance_criteria(requirements_text)
    ac_block = "\n".join(f"- {ac[0]}: {ac[1]}" for ac in acs) if acs else requirements_text

    user_parts: list[str] = [
        f"## Requirements (Acceptance Criteria)\n{ac_block}",
        f"## Phase {phase} Specification\n{phase_md_text}",
    ]
    if git_diff.strip():
        user_parts.append(f"## Git Diff (against {base_branch})\n```diff\n{git_diff}\n```")
    if test_log.strip():
        test_truncated = test_log[-2000:] if len(test_log) > 2000 else test_log
        user_parts.append(f"## Test Output (last 2000 chars)\n```\n{test_truncated}\n```")

    return [
        ChatMessage(
            role="system",
            content=(
                f"You are an AIM validator for phase {phase}. "
                "Assess whether the implementation satisfies "
                "all acceptance criteria for the given phase. "
                f"If ALL criteria are met, respond with: AIM_PHASE_APPROVED: phase-{phase}\n"
                "If gaps exist, produce a structured Gap Report listing each unmet AC."
            ),
        ),
        ChatMessage(role="user", content="\n\n".join(user_parts)),
    ]


def parse_validation_result(text: str, phase: int) -> bool:
    marker = f"AIM_PHASE_APPROVED: phase-{phase}"
    return marker in text


def _load_template(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise MissingFileError(
            f"Validator template not found: {path}",
            hint="Reinstall the package or check aim_toolkit/templates/validator_prompt.txt",
        )


def append_validation_section(path: Path, timestamp: str, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    section = (
        f"\n\n## Validation Attempt — {timestamp}\n\n{body.strip()}\n"
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(section)


def run(
    opts: ValidateOptions,
    client_factory: Callable[..., DeepSeekClient] = DeepSeekClient,
) -> ExitCode:
    repo_root = find_git_repo_root(opts.cwd)
    parent = repo_root.parent / f"{repo_root.name}.aim"
    worktree_root = parent / f"phase-{opts.phase}"
    phase_md = worktree_root / ".ai" / f"phase-{opts.phase}.md"

    req_file = detect_requirements_file(repo_root)
    requirements_text = req_file.read_text(encoding="utf-8")

    if not worktree_root.is_dir():
        raise AimError(
            f"Worktree for phase {opts.phase} not found at {worktree_root}",
            hint=f"Run 'aim phase-start {opts.phase}' first.",
            exit_code=ExitCode.WORKTREE_MISSING,
        )

    if not phase_md.is_file():
        raise AimError(
            f"Phase state file not found: {phase_md}",
            hint=f"Run 'aim phase-start {opts.phase}' to initialize the phase.",
            exit_code=ExitCode.MISSING_FILE,
        )

    phase_md_text = phase_md.read_text(encoding="utf-8")

    api_key = _resolve_api_key()
    client = client_factory(api_key=api_key)

    test_log = ""
    test_runner = opts.test_command or _detect_test_command(repo_root)
    if test_runner:
        logs_dir = worktree_root / ".ai" / "logs"
        test_log_path = logs_dir / f"validate-phase-{opts.phase}.log"
        test_run = run_test_command(test_runner, cwd=worktree_root, log_path=test_log_path)
        test_log = test_run.output

    git_diff = collect_git_diff(worktree_root, opts.base_branch)

    messages = build_validator_messages(
        phase=opts.phase,
        base_branch=opts.base_branch,
        requirements_text=requirements_text,
        phase_md_text=phase_md_text,
        git_diff=git_diff,
        test_log=test_log,
    )

    try:
        response: ChatResponse = client.chat(model=opts.model, messages=messages)
    except DeepSeekApiError:
        raise

    timestamp = _now_iso()
    append_validation_section(phase_md, timestamp, response.content)

    if parse_validation_result(response.content, opts.phase):
        return ExitCode.SUCCESS
    else:
        return ExitCode.VALIDATION_GAPS


def _resolve_api_key() -> str:
    import os

    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise MissingApiKeyError(
            "DEEPSEEK_API_KEY environment variable not set.",
            hint="Set it: export DEEPSEEK_API_KEY=sk-...",
        )
    return key


def _detect_test_command(repo_root: Path) -> str | None:
    toml = repo_root / "pyproject.toml"
    cfg = repo_root / "setup.cfg"
    if toml.is_file() and "pytest" in toml.read_text(encoding="utf-8"):
        return "pytest -x"
    if cfg.is_file() and "pytest" in cfg.read_text(encoding="utf-8"):
        return "pytest -x"
    return None


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
