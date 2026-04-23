from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from importlib import resources

from ..api import DeepSeekClient
from ..config import compute_usd_cost, load_config
from ..contracts import ChatMessage, CostEntry, PhaseTemplate
from ..correlation import CorrelationLogger, new_correlation_id
from ..costs import append_cost, iso_now
from ..errors import AimError, MissingApiKeyError, MissingFileError
from ..exit_codes import ExitCode
from ..git_utils import ensure_gitignore_entry, find_git_repo_root
from ..requirements_io import detect_requirements_file, extract_acceptance_criteria
from ..template_parser import number_is_sentinel, parse_phase_blocks
from ..todo_writer import render_todo


@dataclass
class InitOptions:
    force: bool = False
    quiet: bool = False
    debug: bool = False
    config_path: Path | None = None
    cwd: Path | None = None
    chub_available: bool | None = None


def run(options: InitOptions, *, client_factory=None) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    correlation_id = new_correlation_id("init")
    debug_file = repo_root / ".ai" / "debug" / f"{correlation_id}.log" if options.debug else None
    logger = CorrelationLogger(
        correlation_id,
        quiet=options.quiet,
        debug=options.debug,
        debug_file_path=debug_file,
    )

    config_path = options.config_path or (repo_root / ".ai" / "config.toml")
    config = load_config(config_path if config_path.exists() else None)

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise MissingApiKeyError(
            "DEEPSEEK_API_KEY is not set. `aim init` requires it for template generation."
        )

    req_path = detect_requirements_file(repo_root)
    req_text = req_path.read_text(encoding="utf-8")
    acceptance = extract_acceptance_criteria(req_text)
    logger.info(f"requirements: {req_path.relative_to(repo_root)} ({len(acceptance)} ACs)")

    if not acceptance:
        raise MissingFileError(
            f"{req_path} contains no detectable Acceptance Criteria (pattern AC-NN: ...)."
        )

    templates_dir = repo_root / ".ai-templates"
    ai_dir = repo_root / ".ai"
    costs_path = ai_dir / "costs.jsonl"
    todo_path = ai_dir / "TODO.md"

    _precheck_overwrite(options.force, templates_dir, todo_path)

    templates_dir.mkdir(parents=True, exist_ok=True)
    ai_dir.mkdir(parents=True, exist_ok=True)
    costs_path.touch(exist_ok=True)

    ensure_gitignore_entry(repo_root, [".ai/", "!.ai-templates/"])

    client = (client_factory or DeepSeekClient)(
        api_key=api_key,
        logger=logger,
    )

    system_prompt = _load_init_prompt()
    user_message = _build_user_message(req_text)

    logger.info(f"calling DeepSeek ({config.model_implementation}) for phase decomposition")
    response = client.chat(
        model=config.model_implementation,
        messages=[
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_message),
        ],
    )

    entry = CostEntry(
        ts=iso_now(),
        phase=None,
        subcommand="init",
        model=config.model_implementation,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
        usd=compute_usd_cost(
            config.model_implementation,
            response.input_tokens,
            response.output_tokens,
            config.pricing,
        ),
        correlation_id=correlation_id,
    )
    append_cost(costs_path, entry)

    phases = parse_phase_blocks(response.content)

    if number_is_sentinel(phases):
        logger.error(
            "DeepSeek flagged REQUIREMENTS.md as unclear: "
            + phases[0].body.split("## Notes\n", 1)[-1].strip()
        )
        raise AimError(
            "REQUIREMENTS.md lacks a clear AC structure; strengthen it and re-run.",
            exit_code=ExitCode.MISSING_FILE,
        )

    for phase in phases:
        target = templates_dir / f"phase-{phase.number}.md"
        target.write_text(phase.body, encoding="utf-8")
        logger.info(f"wrote {target.relative_to(repo_root)}")

    chub_available = options.chub_available
    if chub_available is None:
        chub_available = _detect_chub()
    todo_path.write_text(
        render_todo(phases, acceptance, chub_available=chub_available),
        encoding="utf-8",
    )
    logger.info(f"wrote {todo_path.relative_to(repo_root)}")

    logger.info(
        f"done: {len(phases)} phases generated; cost ${entry.usd:.4f} "
        f"({entry.input_tokens} in, {entry.output_tokens} out)"
    )
    return ExitCode.SUCCESS


def _precheck_overwrite(force: bool, templates_dir: Path, todo_path: Path) -> None:
    if force:
        return
    collisions: list[Path] = []
    if templates_dir.exists() and any(templates_dir.glob("phase-*.md")):
        collisions.extend(sorted(templates_dir.glob("phase-*.md")))
    if todo_path.exists():
        collisions.append(todo_path)
    if collisions:
        raise AimError(
            "Existing files would be overwritten: "
            + ", ".join(str(p) for p in collisions)
            + ". Re-run with --force to overwrite.",
            exit_code=ExitCode.BAD_ARGS,
        )


def _load_init_prompt() -> str:
    return resources.files("aim_toolkit.templates").joinpath("init_prompt.txt").read_text(encoding="utf-8")


def _build_user_message(requirements_text: str) -> str:
    return (
        "Here is the project's REQUIREMENTS.md. Decompose it into phases per the rules "
        "in the system prompt. Emit only ```phase blocks.\n\n"
        + "=== REQUIREMENTS.md ===\n"
        + requirements_text
    )


def _detect_chub() -> bool:
    import shutil
    return shutil.which("chub") is not None
