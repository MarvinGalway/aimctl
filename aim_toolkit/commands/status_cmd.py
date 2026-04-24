from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import load_config
from ..correlation import CorrelationLogger, new_correlation_id
from ..costs import read_costs
from ..errors import GitError
from ..exit_codes import ExitCode
from ..git_utils import find_git_repo_root, list_worktree_paths
from .phase_start_cmd import compute_worktree_paths


VALIDATION_STATE_NONE = "NONE"
VALIDATION_STATE_GAPS = "GAPS"
VALIDATION_STATE_APPROVED = "APPROVED"


@dataclass
class PhaseStatus:
    phase: int
    branch: str
    worktree_path: Path | None
    validation_state: str
    cost_so_far: float


@dataclass
class StatusOptions:
    json_output: bool = False
    quiet: bool = False
    debug: bool = False
    config_path: Path | None = None
    cwd: Path | None = None


def run(options: StatusOptions) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    correlation_id = new_correlation_id("status")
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

    phases = _collect_phases(repo_root, config)

    costs = read_costs(repo_root / ".ai" / "costs.jsonl")

    _attach_costs(phases, costs)

    if options.json_output:
        _print_json(phases, costs)
    else:
        _print_table(phases, costs)

    return ExitCode.SUCCESS


def _collect_phases(repo_root: Path, config) -> list[PhaseStatus]:
    phases: list[PhaseStatus] = []
    worktree_paths = list_worktree_paths(repo_root)
    seen = set()

    for wt_path in worktree_paths:
        _add_phase_from_worktree(repo_root, config, wt_path, phases, seen)

    _add_orphan_phases(repo_root, config, phases, seen)

    phases.sort(key=lambda p: p.phase)
    return phases


def _add_phase_from_worktree(
    repo_root: Path, config, wt_path: Path, phases: list[PhaseStatus], seen: set
) -> None:
    branch = _detect_phase_branch(wt_path)
    if branch is None:
        return

    phase_num = _branch_to_phase_num(branch)
    if phase_num is None:
        return

    seen.add(phase_num)

    phase_md = wt_path / ".ai" / f"phase-{phase_num}.md"
    state = _determine_validation_state(phase_md)

    phases.append(PhaseStatus(
        phase=phase_num,
        branch=branch,
        worktree_path=wt_path,
        validation_state=state,
        cost_so_far=0.0,
    ))


def _add_orphan_phases(
    repo_root: Path, config, phases: list[PhaseStatus], seen: set
) -> None:
    todo_path = repo_root / ".ai" / "TODO.md"
    if not todo_path.exists():
        return

    text = todo_path.read_text(encoding="utf-8")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- [ ] Phase ") or stripped.startswith("- [x] Phase "):
            parts = stripped.split()
            try:
                phase_idx = parts.index("Phase")
                phase_num = int(parts[phase_idx + 1].rstrip(":"))
            except (ValueError, IndexError):
                continue
            if phase_num not in seen:
                paths = compute_worktree_paths(
                    repo_root, phase_num, worktree_parent_override=config.worktree_parent
                )
                phases.append(PhaseStatus(
                    phase=phase_num,
                    branch=paths.branch,
                    worktree_path=None,
                    validation_state=VALIDATION_STATE_NONE,
                    cost_so_far=0.0,
                ))
                seen.add(phase_num)


def _detect_phase_branch(wt_path: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(wt_path), "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode == 0:
        branch = result.stdout.strip()
        if branch and branch != "HEAD":
            return branch
    return None


def _branch_to_phase_num(branch: str) -> int | None:
    if not branch.startswith("aim/phase-"):
        return None
    suffix = branch[len("aim/phase-"):]
    try:
        return int(suffix)
    except ValueError:
        return None


def _determine_validation_state(phase_md: Path) -> str:
    if not phase_md.exists():
        return VALIDATION_STATE_NONE
    text = phase_md.read_text(encoding="utf-8")
    if "AIM_PHASE_APPROVED:" in text:
        return VALIDATION_STATE_APPROVED
    if "## Gap Report" in text or "## Validation Attempt" in text:
        return VALIDATION_STATE_GAPS
    return VALIDATION_STATE_NONE


def _attach_costs(phases: list[PhaseStatus], costs: list[dict]) -> None:
    for phase in phases:
        total = sum(
            c.get("usd", 0) or 0
            for c in costs
            if c.get("phase") == phase.phase
        )
        phase.cost_so_far = round(total, 6)


def _print_table(phases: list[PhaseStatus], costs: list[dict]) -> None:
    if not phases:
        print("No phases found.")
        return

    header = f"{'Phase':<8} {'Branch':<20} {'Worktree':<40} {'State':<12} {'Cost (USD)':<12}"
    print(header)
    print("-" * len(header))

    for p in phases:
        wt = str(p.worktree_path) if p.worktree_path else "-"
        print(
            f"{p.phase:<8} {p.branch:<20} {wt:<40} {p.validation_state:<12} {p.cost_so_far:<12.4f}"
        )

    total_cost = round(sum(c.get("usd", 0) or 0 for c in costs), 4)
    print(f"\nTotal cost: ${total_cost:.4f}")


def _print_json(phases: list[PhaseStatus], costs: list[dict]) -> None:
    data = {
        "phases": [
            {
                "phase": p.phase,
                "branch": p.branch,
                "worktree_path": str(p.worktree_path) if p.worktree_path else None,
                "validation_state": p.validation_state,
                "cost_so_far": p.cost_so_far,
            }
            for p in phases
        ],
        "total_cost": round(sum(c.get("usd", 0) or 0 for c in costs), 6),
    }
    print(json.dumps(data, indent=2))
