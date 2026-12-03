"""Immutable connection state and JSON boundary validation."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal, NotRequired, TypedDict


@dataclass(frozen=True)
class Connection:
    library_root: Path
    registry_data: str

    @property
    def data_dir(self) -> Path:
        return self.library_root / self.registry_data


@dataclass(frozen=True)
class ConnectionReady:
    connection: Connection
    config_path: Path
    action: Literal["validated", "created", "connected"] = "validated"
    status: Literal["ready"] = "ready"


@dataclass(frozen=True)
class SetupRequired:
    config_path: Path
    code: str
    message: str
    actions: tuple[str, ...]
    candidates: tuple[str, ...] = ()
    status: Literal["setup_required"] = "setup_required"


ConnectionResult = ConnectionReady | SetupRequired


class ConnectionStatus(TypedDict):
    status: Literal["ready", "setup_required"]
    config_path: str
    library_root: NotRequired[str]
    registry_data: NotRequired[str]
    action: NotRequired[str]
    code: NotRequired[str]
    message: NotRequired[str]
    actions: NotRequired[list[str]]
    candidates: NotRequired[list[str]]


def connection_status(result: ConnectionResult) -> ConnectionStatus:
    """Convert typed connection state to the shared CLI/MCP wire response."""
    if isinstance(result, ConnectionReady):
        return {
            "status": result.status,
            "config_path": str(result.config_path),
            "library_root": str(result.connection.library_root),
            "registry_data": result.connection.registry_data,
            "action": result.action,
        }
    return {
        "status": result.status,
        "config_path": str(result.config_path),
        "code": result.code,
        "message": result.message,
        "actions": list(result.actions),
        "candidates": list(result.candidates),
    }


def parse_connection(raw: object, config_path: Path) -> Connection | SetupRequired:
    """Validate persisted fields without reading or changing the filesystem."""
    error = SetupRequired(
        config_path,
        "invalid_connection_config",
        "Connection must contain schema_version 1, an absolute library_root, "
        "and a safe relative registry_data path.",
        ("Run setup connect PATH or setup create PATH with this --config path.",),
    )
    if not isinstance(raw, dict) or set(raw) != {
        "schema_version",
        "library_root",
        "registry_data",
    }:
        return error
    version = raw.get("schema_version")
    root = raw.get("library_root")
    registry = raw.get("registry_data")
    if type(version) is not int or version != 1:
        return error
    if (
        not isinstance(root, str)
        or not root
        or "\0" in root
        or not Path(root).is_absolute()
    ):
        return error
    if (
        not isinstance(registry, str)
        or not registry
        or "\0" in registry
        or "\\" in registry
        or PurePosixPath(registry).is_absolute()
        or any(part in ("", ".", "..") for part in registry.split("/"))
    ):
        return error
    return Connection(Path(root), registry)
