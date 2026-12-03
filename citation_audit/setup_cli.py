"""CLI adapter for explicit library selection shared with the plugin."""

from __future__ import annotations

import argparse
import json

from citation_audit.connection import (
    configure_connection,
    connection_status,
    get_connection_status,
)


def add_setup_commands(
    subcommands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    from pathlib import Path

    setup = subcommands.add_parser("setup", help="Connect or create a local library")
    commands = setup.add_subparsers(dest="setup_command", required=True)
    for name in ("create", "connect"):
        command = commands.add_parser(name, help=name.capitalize() + " a local library")
        command.add_argument("library", type=Path)
        command.add_argument(
            "--config",
            type=Path,
            help="Connection JSON file; default: user configuration directory",
        )
        if name == "connect":
            command.add_argument(
                "--policy", type=Path, help="Select a relative registry_data directory"
            )
    status = commands.add_parser(
        "status", help="Validate and show the selected library"
    )
    status.add_argument("--config", type=Path)


def run_setup(args: argparse.Namespace) -> int:
    if args.setup_command == "status":
        result = get_connection_status(args.config)
    else:
        result = connection_status(
            configure_connection(
                args.setup_command,
                args.library,
                args.config,
                getattr(args, "policy", None),
            )
        )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "ready" else 2
