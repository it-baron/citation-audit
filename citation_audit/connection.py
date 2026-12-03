"""Explicit, local library onboarding; connect never initializes a library."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Literal

from citation_audit.connection_models import (
    Connection,
    ConnectionReady,
    ConnectionResult,
    ConnectionStatus,
    SetupRequired,
    connection_status,
    parse_connection,
)
from citation_audit.library import initialize_library
from citation_audit.policy import read_policy

__all__ = [
    "Connection",
    "ConnectionReady",
    "ConnectionResult",
    "ConnectionStatus",
    "SetupRequired",
    "configure_connection",
    "connection_status",
    "default_connection_path",
    "get_connection_status",
    "resolve_connection",
]

REGISTRIES = ("quotes", "references", "publications")
RECORD_COLUMNS = {"id", "title", "text", "meta", "payload", "created_at", "supersedes"}
SETUP_ACTION = "Run citation-audit setup connect PATH or setup create PATH with an explicit library path."


def default_connection_path() -> Path:
    return Path.home() / ".config" / "citation-audit" / "connection.json"


def _problem(
    config_path: Path,
    code: str,
    message: str,
    *,
    actions: tuple[str, ...] = (SETUP_ACTION,),
    candidates: tuple[str, ...] = (),
) -> SetupRequired:
    return SetupRequired(config_path, code, message, actions, candidates)


def _config_path(config_path: Path | None) -> Path:
    return (
        (config_path if config_path is not None else default_connection_path())
        .expanduser()
        .absolute()
    )


def _validate_library(connection: Connection, config: Path) -> ConnectionResult:
    """Check only schema compatibility using read-only SQLite connections."""
    try:
        root = connection.library_root.resolve()
        directory = connection.data_dir.resolve()
        if not root.is_dir():
            return _problem(
                config,
                "library_missing",
                "The selected library directory does not exist.",
            )
        if not directory.is_relative_to(root):
            return _problem(
                config,
                "registry_outside_library",
                "The registry directory must stay inside the selected library.",
            )
        for kind in REGISTRIES:
            path = directory / (kind + ".sqlite")
            if not path.resolve().is_relative_to(root):
                return _problem(
                    config,
                    "registry_outside_library",
                    "A registry database points outside the selected library.",
                )
            if not path.is_file():
                return _problem(
                    config,
                    "registry_missing",
                    f"Missing {kind}.sqlite in {connection.registry_data}.",
                    actions=(
                        "Select a library containing all three registry databases, or use setup create for a new empty directory.",
                    ),
                )
            with closing(
                sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
            ) as db:
                db.execute("PRAGMA query_only=ON")
                tables = dict(db.execute("SELECT name,type FROM sqlite_master"))
                columns = {row[1] for row in db.execute("PRAGMA table_info(records)")}
                fts_columns = {
                    row[1] for row in db.execute("PRAGMA table_info(records_fts)")
                }
                if (
                    tables.get("records") != "table"
                    or not RECORD_COLUMNS <= columns
                    or tables.get("records_fts") != "table"
                    or not {"title", "text", "meta"} <= fts_columns
                ):
                    return _problem(
                        config,
                        "unsupported_library_schema",
                        f"{kind}.sqlite lacks the supported records/FTS schema.",
                    )
                if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                    return _problem(
                        config,
                        "unsupported_library_schema",
                        f"{kind}.sqlite uses a newer schema version.",
                    )
                if "schema_migrations" in tables:
                    versions = {
                        row[0]
                        for row in db.execute("SELECT version FROM schema_migrations")
                    }
                    if not versions <= {1}:
                        return _problem(
                            config,
                            "unsupported_library_schema",
                            f"{kind}.sqlite has unsupported migration versions.",
                            actions=(
                                "Use a compatible citation-audit release; the existing database was not changed.",
                            ),
                        )
                db.execute(
                    "SELECT bm25(records_fts) FROM records_fts WHERE records_fts MATCH ? LIMIT 0",
                    ("validation",),
                )
        normalized = Connection(root, directory.relative_to(root).as_posix())
        return ConnectionReady(normalized, config)
    except (OSError, sqlite3.Error, ValueError) as error:
        return _problem(
            config,
            "library_unreadable",
            "Cannot validate the library read-only: " + str(error),
            actions=(
                "Check the selected path, file permissions and SQLite schema, then retry setup connect.",
            ),
        )


def _select_connection(
    root: Path, config: Path, policy: Path | None
) -> Connection | SetupRequired:
    if not root.is_dir():
        return _problem(
            config,
            "library_missing",
            "Select an existing library directory, or use setup create for a new one.",
        )
    if policy is not None:
        return Connection(root, read_policy(policy.expanduser()).registry_data)
    candidates = tuple(
        sorted(
            path.relative_to(root).as_posix()
            for path in (root / "data", *sorted((root / "registries").glob("*/data")))
            if path.is_dir()
        )
    )
    if not candidates:
        return _problem(
            config,
            "library_not_found",
            "No registry directory found at data or registries/*/data.",
            actions=(
                "Select the library root, or supply --policy PATH with its relative registry_data directory.",
            ),
        )
    if len(candidates) != 1:
        return _problem(
            config,
            "ambiguous_library",
            "More than one registry directory exists; select one explicitly.",
            actions=(
                "Supply --policy PATH whose registry_data selects one of the listed directories.",
            ),
            candidates=candidates,
        )
    return Connection(root, candidates[0])


def _save_connection(connection: Connection, config: Path) -> None:
    """Replace the configuration atomically after validation; source data is untouched."""
    config.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".connection-", suffix=".json", dir=config.parent
    )
    path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema_version": 1,
                    "library_root": str(connection.library_root),
                    "registry_data": connection.registry_data,
                },
                handle,
                indent=2,
                sort_keys=True,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(path, config)
    finally:
        path.unlink(missing_ok=True)


def configure_connection(
    mode: Literal["create", "connect"],
    root: Path,
    config_path: Path | None = None,
    policy_path: Path | None = None,
) -> ConnectionResult:
    """Create an empty library or validate an existing one, then save its selection."""
    config = _config_path(config_path)
    try:
        root = root.expanduser().resolve()
        if mode not in ("create", "connect"):
            return _problem(
                config, "invalid_mode", "Setup mode must be create or connect."
            )
        if config.resolve().is_relative_to(root):
            return _problem(
                config,
                "config_inside_library",
                "Keep connection configuration outside the selected library to preserve its contents.",
                actions=(
                    "Omit --config to use the user configuration directory, or select a config path outside the library.",
                ),
            )
        if mode == "create":
            if policy_path is not None:
                return _problem(
                    config,
                    "create_policy_not_supported",
                    "A new library uses data; --policy applies only to setup connect.",
                )
            if root.exists() and (
                not root.is_dir() or next(root.iterdir(), None) is not None
            ):
                return _problem(
                    config,
                    "destination_not_empty",
                    "Creation requires a new or empty directory.",
                    actions=(
                        "Choose a new empty destination, or use setup connect for an existing library.",
                    ),
                )
            initialize_library(root)
            selected: Connection | SetupRequired = Connection(root, "data")
        else:
            selected = _select_connection(root, config, policy_path)
        if isinstance(selected, SetupRequired):
            return selected
        checked = _validate_library(selected, config)
        if isinstance(checked, SetupRequired):
            return checked
    except (OSError, ValueError, sqlite3.Error) as error:
        return _problem(
            config,
            "setup_failed",
            "Cannot configure this library: " + str(error),
            actions=(
                "Check the selected path and policy. Existing connection configuration was preserved.",
            ),
        )
    try:
        _save_connection(checked.connection, config)
    except (OSError, ValueError) as error:
        return _problem(
            config,
            "connection_save_failed",
            "Library validation succeeded, but connection configuration could not be saved: "
            + str(error),
            actions=(
                "Check configuration-directory permissions and retry setup connect. The previous connection is preserved.",
            ),
        )
    return replace(checked, action="created" if mode == "create" else "connected")


def resolve_connection(config_path: Path | None = None) -> ConnectionResult:
    """Return a validated explicit selection, or an actionable setup-required state."""
    config = _config_path(config_path)
    try:
        if not config.exists():
            return _problem(
                config, "connection_missing", "No library is connected yet."
            )
        if config.stat().st_size > 64 * 1024:
            return _problem(
                config,
                "invalid_connection_config",
                "Connection configuration exceeds 64 KiB.",
            )
        parsed = parse_connection(
            json.loads(config.read_text(encoding="utf-8")), config
        )
        if isinstance(parsed, SetupRequired):
            return parsed
        return _validate_library(parsed, config)
    except (OSError, ValueError) as error:
        return _problem(
            config,
            "invalid_connection_config",
            "Cannot read connection configuration: " + str(error),
        )


def get_connection_status(config_path: Path | None = None) -> ConnectionStatus:
    return connection_status(resolve_connection(config_path))
