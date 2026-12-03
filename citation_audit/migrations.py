"""Versioned SQLite schema migrations for empty local libraries and imports."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Migration:
    version: int
    statements: tuple[str, ...]


RECORDS = (
    "CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, title TEXT NOT NULL, "
    "text TEXT NOT NULL, meta TEXT NOT NULL, payload TEXT NOT NULL, "
    "created_at TEXT NOT NULL, supersedes TEXT NOT NULL DEFAULT '')",
    "CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5("
    "title,text,meta,content='records',content_rowid='rowid',"
    "tokenize='unicode61 remove_diacritics 2')",
    "CREATE TRIGGER IF NOT EXISTS records_insert AFTER INSERT ON records BEGIN "
    "INSERT INTO records_fts(rowid,title,text,meta) "
    "VALUES(new.rowid,new.title,new.text,new.meta); END",
    "CREATE TRIGGER IF NOT EXISTS records_no_update BEFORE UPDATE ON records "
    "BEGIN SELECT RAISE(ABORT,'append-only records'); END",
    "CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records "
    "BEGIN SELECT RAISE(ABORT,'append-only records'); END",
)
DOCUMENTS = (
    "CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, "
    "sha256 TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL)",
    "CREATE TRIGGER IF NOT EXISTS documents_no_update BEFORE UPDATE ON documents "
    "BEGIN SELECT RAISE(ABORT,'append-only documents'); END",
    "CREATE TRIGGER IF NOT EXISTS documents_no_delete BEFORE DELETE ON documents "
    "BEGIN SELECT RAISE(ABORT,'append-only documents'); END",
)
REGISTRY_MIGRATIONS = (Migration(1, RECORDS),)
STAGING_MIGRATIONS = (
    Migration(
        1,
        tuple(
            statement.replace("records_insert", "staging_insert")
            for statement in RECORDS
        )
        + DOCUMENTS,
    ),
)


def migrate_database(path: Path, kind: Literal["registry", "staging"]) -> None:
    """Apply each migration once, atomically; preserve all existing records."""
    migrations = REGISTRY_MIGRATIONS if kind == "registry" else STAGING_MIGRATIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)"
        )
        applied = {
            row[0] for row in db.execute("SELECT version FROM schema_migrations")
        }
        known = {migration.version for migration in migrations}
        if not applied.issubset(known):
            raise ValueError("Library schema is newer than this package")
        for migration in migrations:
            if migration.version not in applied:
                for statement in migration.statements:
                    db.execute(statement)
                db.execute(
                    "INSERT INTO schema_migrations(version) VALUES (?)",
                    (migration.version,),
                )
