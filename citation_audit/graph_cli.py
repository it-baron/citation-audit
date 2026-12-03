"""CLI adapters for append-only graph validation and search reports."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .evidence_graph import query_graph, validate_graph
from .graph_models import read_graph
from .policy import Policy, read_policy
from .store import Store


def add_graph_commands(subparsers: argparse._SubParsersAction) -> None:
    graph = subparsers.add_parser(
        "graph", help="Validate and search a declarative evidence graph"
    )
    commands = graph.add_subparsers(dest="graph_command", required=True)
    for name, description in (
        ("validate", "Check graph structure and literal provenance"),
        ("search", "Search claims or suggest explicit cross-context analogies"),
    ):
        command = commands.add_parser(name, help=description)
        command.add_argument("graph_path", type=Path)
        command.add_argument("--library", type=Path, required=True)
        command.add_argument("--policy", type=Path)
        command.add_argument("--output", type=Path, required=True)
        if name == "search":
            command.add_argument("--problem", default="")
            command.add_argument("--context", default="")
            command.add_argument("--query", default="")
            command.add_argument("--analogous-to", default="")
            command.add_argument("--limit", type=int, default=20)


def run_graph(args: argparse.Namespace) -> int:
    try:
        if args.output.exists():
            raise ValueError("Output already exists; choose a new report path")
        policy = read_policy(args.policy) if args.policy else Policy()
        library = args.library.resolve()
        store = Store(library, data_dir=library / policy.registry_data)
        if args.graph_command == "validate":
            result = validate_graph(read_graph(args.graph_path), store).to_dict()
        elif args.graph_command == "search":
            result = query_graph(
                args.graph_path,
                store,
                problem=args.problem,
                context=args.context,
                query=args.query,
                analogous_to=args.analogous_to,
                limit=args.limit,
            )
        else:
            raise ValueError("Unknown graph command")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        validation = result.get("validation", result)
        errors = sum(issue["severity"] == "error" for issue in validation["issues"])
        warnings = sum(issue["severity"] == "warning" for issue in validation["issues"])
        print(
            f"graph: {result['status']}; {errors} errors; {warnings} warnings; report: {args.output}"
        )
        return 1 if result["status"] == "invalid" else 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print("citation-audit graph: " + str(error), file=sys.stderr)
        return 2
