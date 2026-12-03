"""Read-only SQLite snapshots and allowlisted registered source files."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path, PurePosixPath

from citation_audit.connection import Connection
from citation_audit.github_setup_models import RegisteredFile, SetupFailure
from citation_audit.ingestion import stage_path

SOURCE_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".txt",
    ".md",
    ".docx",
    ".xlsx",
    ".json",
}


def relative_path(value: str, code: str = "unsafe_path") -> str:
    if (
        not value
        or "\\" in value
        or "${{" in value
        or any(ord(char) < 32 for char in value)
        or PurePosixPath(value).is_absolute()
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise SetupFailure(
            code,
            "A selected path is not a portable relative path.",
            "Use paths relative to their library or repository root, without traversal or control characters.",
        )
    return value


def file_hash(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def backup_database(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 30

    def progress(_status: int, _remaining: int, _total: int) -> None:
        if time.monotonic() > deadline:
            raise SetupFailure(
                "database_busy",
                "SQLite snapshot did not complete within 30 seconds.",
                "Pause the library writer and retry; source databases were not changed.",
            )

    with closing(
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as original:
        original.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(destination)) as copied:
            original.backup(copied, pages=256, progress=progress, sleep=0.1)


def registered_files(database: Path, staging: bool) -> tuple[RegisteredFile, ...]:
    values: set[RegisteredFile] = set()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for table in ("records", "documents") if staging else ("records",):
            rows = db.execute(
                "SELECT DISTINCT json_extract(payload,'$.attributes.repository_path'),"
                "json_extract(payload,'$.attributes.local_path'),"
                "json_extract(payload,'$.attributes.source_sha256'),"
                "json_extract(payload,'$.attributes.sha256'),"
                "json_extract(payload,'$.attributes.asset_path'),"
                "json_extract(payload,'$.attributes.asset_sha256') FROM " + table
            )
            for (
                repository_path,
                local_path,
                source_sha,
                sha,
                asset_path,
                asset_sha,
            ) in rows:
                for path, digest in (
                    (repository_path or local_path, source_sha or sha),
                    (asset_path, asset_sha),
                ):
                    if path:
                        if not isinstance(path, str) or (
                            digest and not isinstance(digest, str)
                        ):
                            raise SetupFailure(
                                "invalid_source_record",
                                "A registered source path or hash is malformed.",
                                "Correct the source registration through the library's append-only process.",
                            )
                        values.add(
                            RegisteredFile(
                                relative_path(path, "unportable_source_path"),
                                digest or "",
                            )
                        )
    return tuple(sorted(values, key=lambda value: (value.path, value.sha256)))


def prepare_snapshot(
    connection: Connection, directory: Path, *, external: bool
) -> tuple[RegisteredFile, ...]:
    root = connection.library_root
    databases = tuple(
        connection.data_dir / (kind + ".sqlite")
        for kind in ("quotes", "references", "publications")
    )
    stage = stage_path(root)
    if stage.exists():
        databases += (stage,)
    selected: dict[str, str] = {}
    sources: set[RegisteredFile] = set()
    for database in databases:
        if not database.resolve().is_relative_to(root):
            raise SetupFailure(
                "registry_outside_library",
                "A registry points outside the selected library.",
                "Use a portable library with databases inside its root.",
            )
        name = database.relative_to(root).as_posix()
        relative_path(name)
        if not external and any(
            (root / Path(*Path(name).parts[:index])).is_symlink()
            for index in range(1, len(Path(name).parts) + 1)
        ):
            raise SetupFailure(
                "in_repository_database_symlink",
                "An in-repository database uses a symlink and is not portable in a clean checkout.",
                "Use regular registry database files inside the repository.",
            )
        wal = Path(str(database) + "-wal")
        if not external and wal.exists() and wal.stat().st_size > 32:
            raise SetupFailure(
                "in_repository_wal_active",
                "An in-repository database has an active WAL; committing only its main file could omit records.",
                "Close or checkpoint the database using its owning application, then rerun; setup will not change a live database.",
            )
        backup = directory / name
        backup_database(database, backup)
        selected[name] = file_hash(backup if external else database)
        sources.update(registered_files(backup, database == stage))
    for registered in sorted(sources, key=lambda source: source.path):
        name = registered.path
        path = root / name
        if not external and any(
            (root / Path(*Path(name).parts[:index])).is_symlink()
            for index in range(1, len(Path(name).parts) + 1)
        ):
            raise SetupFailure(
                "in_repository_source_symlink",
                "An in-repository registered source uses a symlink and is not portable in a clean checkout.",
                "Use registered regular files inside the repository; external snapshots may copy source bytes safely.",
            )
        if (
            any(part.startswith(".") for part in Path(name).parts)
            or Path(name).stem.casefold() in {"credentials", "tokens", "secrets"}
            or path.suffix.lower() not in SOURCE_SUFFIXES
        ):
            raise SetupFailure(
                "unsupported_source_path",
                "A registered path is not an allowed source-document or image file.",
                "Keep credentials, Git metadata and unsupported assets outside the registered source set.",
            )
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise SetupFailure(
                "source_unavailable",
                "A registered source is missing or points outside the library.",
                "Restore the original registered file inside the library before retrying.",
            )
        actual = file_hash(path)
        if registered.sha256 and actual != registered.sha256:
            raise SetupFailure(
                "source_hash_mismatch",
                "A registered source no longer matches its recorded SHA-256.",
                "Resolve its provenance through the library's append-only process before exporting.",
            )
        if name in selected and selected[name] != actual:
            raise SetupFailure(
                "source_path_conflict",
                "Registered source and database paths conflict.",
                "Correct the source registration before retrying.",
            )
        selected[name] = actual
        if external:
            destination = directory / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
            if file_hash(destination) != actual or file_hash(path) != actual:
                raise SetupFailure(
                    "source_changed_during_copy",
                    "A registered source changed while it was copied.",
                    "Pause its writer and retry; the external source was not modified.",
                )
    return tuple(
        RegisteredFile(path, digest) for path, digest in sorted(selected.items())
    )
