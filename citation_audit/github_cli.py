"""CLI adapter for private GitHub library setup."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from citation_audit.github_setup import prepare_github


def add_github_commands(
    subcommands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    github = subcommands.add_parser(
        "github", help="Prepare private GitHub citation workflows"
    )
    commands = github.add_subparsers(dest="github_command", required=True)
    setup = commands.add_parser(
        "setup", help="Prepare the connected library for GitHub Actions and Git LFS"
    )
    setup.add_argument("--repository", type=Path, required=True)
    setup.add_argument("--document", action="append", required=True)
    setup.add_argument("--config", type=Path)
    setup.add_argument(
        "--destination",
        default="citation-library",
        help="New relative directory for an external library snapshot",
    )


def run_github(args: argparse.Namespace) -> int:
    result = prepare_github(
        args.repository, tuple(args.document), args.config, args.destination
    )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ready" else 2
