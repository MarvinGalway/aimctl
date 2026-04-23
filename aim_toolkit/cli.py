from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from . import __version__
from .commands.init_cmd import InitOptions, run as init_run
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
