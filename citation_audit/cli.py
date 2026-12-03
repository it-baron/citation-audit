"""Command-line entrypoint: initialize, import and audit local evidence."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="citation-audit", description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    initialize = subcommands.add_parser(
        "init", help="Initialize an empty local library"
    )
    initialize.add_argument("library", type=Path)
    ingest = subcommands.add_parser("import", help="Append a source to the local index")
    ingest.add_argument("document", type=Path)
    ingest.add_argument("--library", type=Path, required=True)
    for field in ("title", "authors", "year", "doi"):
        ingest.add_argument("--" + field, default="")
    check = subcommands.add_parser("check", help="Audit every document paragraph")
    check.add_argument("document", type=Path)
    check.add_argument("--library", type=Path, required=True)
    check.add_argument("--policy", type=Path, required=True)
    check.add_argument(
        "--output", type=Path, required=True, help="New JSON report path"
    )
    return parser


def write_reports(output: Path, payload: str, html: str) -> None:
    """Keep existing reports and inputs intact; never silently replace a snapshot."""
    if output.suffix.lower() != ".json":
        raise ValueError("Report output must end in .json")
    html_output = output.with_suffix(".html")
    if output.exists() or html_output.exists():
        raise ValueError("Report already exists; choose a new output path")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        handle.write(payload + "\n")
    with html_output.open("x", encoding="utf-8") as handle:
        handle.write(html)


def run_command(args: argparse.Namespace) -> int:
    from .library import initialize_library
    from .store import Store

    if args.command == "init":
        initialize_library(args.library)
        print("Library initialized")
        return 0
    if args.command == "import":
        from .ingestion import index_bytes

        result = index_bytes(
            Store(args.library),
            args.document.name,
            args.document.read_bytes(),
            args.title,
            args.authors,
            args.year,
            args.doi,
        )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0

    from .document_audit import audit_document
    from .policy import read_policy
    from .report import render_report

    policy = read_policy(args.policy)
    root = args.library.resolve()
    store = Store(root, root / policy.registry_data)
    report = audit_document(args.document, store, policy)
    write_reports(
        args.output,
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True),
        render_report(report),
    )
    # Paragraph/source text belongs only in the report, never a public CI log.
    print("Citation audit: " + report.status)
    print("JSON and HTML reports written")
    return 1 if report.status == "fail" else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        return run_command(args)
    except (OSError, ValueError, sqlite3.Error) as error:
        print("citation-audit: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
