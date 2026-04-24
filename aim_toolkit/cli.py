from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from . import __version__
from .commands.init_cmd import InitOptions, run as init_run
from .commands.phase_start_cmd import PhaseStartOptions, run as phase_start_run
from .commands.validate_cmd import ValidateOptions, run as validate_run
from .commands.phase_merge_cmd import MergeOptions, run as phase_merge_run
from .commands.rollback_cmd import RollbackOptions, run as phase_rollback_run
from .commands.status_cmd import StatusOptions, run as status_run
from .commands.cost_cmd import CostOptions, run as cost_run
from .errors import AimError
from .exit_codes import ExitCode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aim", description="AIM toolkit dispatcher")
    parser.add_argument("--version", action="version", version=f"aim {__version__}")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--quiet", "-q", action="store_true", help="Suppress informational output")
    common.add_argument("--debug", action="store_true", help="Verbose logging to .ai/debug/<correlation-id>.log")
    common.add_argument("--config", dest="config_path", type=Path, default=None, help="Override config file path")

    sub = parser.add_subparsers(dest="subcommand", required=True)

    init_p = sub.add_parser("init", parents=[common], help="Bootstrap AIM state in the current repo")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing templates/TODO.md without prompting")

    ps_p = sub.add_parser(
        "phase-start",
        parents=[common],
        help="Create an isolated worktree for phase N and launch aider",
    )
    ps_p.add_argument("phase", help="Phase number (positive integer)")
    ps_p.add_argument("--base", default=None, help="Base branch (default: main)")
    ps_p.add_argument("--no-aider", action="store_true", help="Skip aider launch")

    val_p = sub.add_parser(
        "validate",
        parents=[common],
        help="Validate phase N against requirements with fresh-context DeepSeek call",
    )
    val_p.add_argument("phase", help="Phase number (positive integer)")
    val_p.add_argument("--model", default=None, help="Overrides model_validation in config")
    val_p.add_argument("--test-command", default=None, help="Override the test command")

    merge_p = sub.add_parser(
        "phase-merge",
        parents=[common],
        help="Merge phase N into main after enforcing all gates",
    )
    merge_p.add_argument("phase", help="Phase number (positive integer)")
    merge_p.add_argument("--keep-branch", action="store_true", help="Keep the phase branch after merge")

    roll_p = sub.add_parser(
        "phase-rollback",
        parents=[common],
        help="Discard worktree and optionally branch for phase N",
    )
    roll_p.add_argument("phase", help="Phase number (positive integer)")
    roll_p.add_argument("--delete-branch", action="store_true", help="Also delete the phase branch")
    roll_p.add_argument("--cleanup", action="store_true", help="Prune stale worktree metadata")

    stat_p = sub.add_parser(
        "status",
        parents=[common],
        help="Show toolkit state at a glance",
    )
    stat_p.add_argument("--json", action="store_true", help="Output as JSON")

    cost_p = sub.add_parser(
        "cost",
        parents=[common],
        help="Report DeepSeek API spend",
    )
    cost_p.add_argument("--phase", type=int, default=None, help="Filter by phase number")
    cost_p.add_argument("--since", default=None, help="Filter by date (ISO-8601, e.g. 2026-04-01)")

    return parser


def main(argv: list[str] | None = None) -> int:
    _install_sigint_handler()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.subcommand == "init":
            options = InitOptions(
                force=args.force,
                quiet=args.quiet,
                debug=args.debug,
                config_path=args.config_path,
            )
            return int(init_run(options))
        if args.subcommand == "phase-start":
            ps_options = PhaseStartOptions(
                phase=args.phase,
                base=args.base,
                no_aider=args.no_aider,
                quiet=args.quiet,
                debug=args.debug,
                config_path=args.config_path,
            )
            return int(phase_start_run(ps_options))
        if args.subcommand == "validate":
            try:
                phase_val = int(args.phase)
            except ValueError:
                print(f"error: invalid phase number: {args.phase}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            if phase_val < 1:
                print(f"error: phase must be a positive integer, got {phase_val}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            model = args.model or "deepseek/deepseek-chat"
            val_options = ValidateOptions(
                phase=phase_val,
                model=model,
                test_command=args.test_command,
                quiet=args.quiet,
                debug=args.debug,
            )
            return int(validate_run(val_options))
        if args.subcommand == "phase-merge":
            try:
                phase_val = int(args.phase)
            except ValueError:
                print(f"error: invalid phase number: {args.phase}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            if phase_val < 1:
                print(f"error: phase must be a positive integer, got {phase_val}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            merge_options = MergeOptions(
                phase=phase_val,
                keep_branch=args.keep_branch,
                quiet=args.quiet,
                debug=args.debug,
            )
            return int(phase_merge_run(merge_options))
        if args.subcommand == "phase-rollback":
            try:
                phase_val = int(args.phase)
            except ValueError:
                print(f"error: invalid phase number: {args.phase}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            if phase_val < 1:
                print(f"error: phase must be a positive integer, got {phase_val}", file=sys.stderr)
                return int(ExitCode.BAD_ARGS)
            roll_options = RollbackOptions(
                phase=phase_val,
                delete_branch=args.delete_branch,
                cleanup=args.cleanup,
                quiet=args.quiet,
                debug=args.debug,
                config_path=args.config_path,
            )
            return int(phase_rollback_run(roll_options))
        if args.subcommand == "status":
            status_options = StatusOptions(
                json_output=args.json,
                quiet=args.quiet,
                debug=args.debug,
                config_path=args.config_path,
            )
            return int(status_run(status_options))
        if args.subcommand == "cost":
            cost_options = CostOptions(
                phase=args.phase,
                since=args.since,
                quiet=args.quiet,
                debug=args.debug,
                config_path=args.config_path,
            )
            return int(cost_run(cost_options))
        parser.error(f"Unknown subcommand: {args.subcommand}")
        return int(ExitCode.BAD_ARGS)
    except AimError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return int(exc.exit_code)
    except KeyboardInterrupt:
        return int(ExitCode.SIGINT)


def _install_sigint_handler() -> None:
    def _handler(signum, frame):  # noqa: ARG001
        raise KeyboardInterrupt()

    try:
        signal.signal(signal.SIGINT, _handler)
    except ValueError:
        pass


if __name__ == "__main__":
    sys.exit(main())
