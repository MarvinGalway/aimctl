from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..config import load_config
from ..correlation import CorrelationLogger, new_correlation_id
from ..costs import read_costs
from ..exit_codes import ExitCode
from ..git_utils import find_git_repo_root
from .phase_start_cmd import validate_phase_number


@dataclass
class CostOptions:
    phase: int | None = None
    since: str | None = None
    quiet: bool = False
    debug: bool = False
    config_path: Path | None = None
    cwd: Path | None = None


def run(options: CostOptions) -> ExitCode:
    cwd = options.cwd or Path.cwd()
    repo_root = find_git_repo_root(cwd)

    correlation_id = new_correlation_id("cost")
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

    costs = read_costs(repo_root / ".ai" / "costs.jsonl")

    if not costs:
        print("No cost data found.")
        return ExitCode.SUCCESS

    if options.phase is not None:
        phase = validate_phase_number(options.phase)
        costs = [c for c in costs if c.get("phase") == phase]

    if options.since:
        try:
            since_str = options.since.replace("Z", "+00:00")
            since_dt = datetime.fromisoformat(since_str)
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            print(f"error: invalid --since date format: {options.since!r}", file=__import__("sys").stderr)
            return ExitCode.BAD_ARGS
        costs = [c for c in costs if _parse_ts(c.get("ts", "")) >= since_dt]

    _print_cost_table(costs)

    return ExitCode.SUCCESS


def _parse_ts(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _print_cost_table(costs: list[dict]) -> None:
    if not costs:
        return

    header = f"{'Phase':<8} {'Subcommand':<16} {'Model':<30} {'Calls':<8} {'Input':<12} {'Output':<12} {'USD':<12}"
    print(header)
    print("-" * len(header))

    by_key: dict[tuple, dict] = {}
    for c in costs:
        key = (c.get("phase"), c.get("subcommand"), c.get("model"))
        if key not in by_key:
            by_key[key] = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0}
        by_key[key]["calls"] += 1
        by_key[key]["input_tokens"] += c.get("input_tokens", 0)
        by_key[key]["output_tokens"] += c.get("output_tokens", 0)
        by_key[key]["usd"] += c.get("usd", 0) or 0

    for (phase, subcommand, model), agg in sorted(by_key.items()):
        phase_str = str(phase) if phase is not None else "-"
        print(
            f"{phase_str:<8} {subcommand:<16} {model:<30} "
            f"{agg['calls']:<8} {agg['input_tokens']:<12} {agg['output_tokens']:<12} {agg['usd']:<12.4f}"
        )

    total_usd = round(sum(c.get("usd", 0) or 0 for c in costs), 4)
    print(f"\nTotal: ${total_usd:.4f}")
