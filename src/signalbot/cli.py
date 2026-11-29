"""Command-line entry point."""

import argparse
import sys
from collections.abc import Sequence

from signalbot.config import load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="signalbot", description="Signal-only crypto research assistant"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config", help="validate and print the settings (no secrets)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "config":
        print(load_config().model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
