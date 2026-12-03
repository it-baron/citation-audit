"""REQ-001: A fresh portable library supports the first import."""

import hashlib
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from citation_audit.api import ResearchAPI
from citation_audit.ingestion import initialize_stage
from citation_audit.library import initialize_library
from citation_audit.store import Store


class LibraryTests(unittest.TestCase):
    def test_empty_library_first_upload_search_and_duplicate(self):
        # REQ-001: New installations need no research corpus to start.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            initialize_library(root)
            before = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (root / "data").glob("*.sqlite")
            }
            api = ResearchAPI(Store(root))
            self.assertEqual(api.documents(), {"documents": []})
            self.assertEqual(api.search()["total"], 0)
            imported = api.upload(
                "sample.txt",
                b"Synthetic exact source passage.",
                title="Synthetic paper",
                authors="A. Example",
                year="2026",
            )
            self.assertFalse(imported["duplicate"])
            hits = api.search("Synthetic exact", imported["document_id"])
            self.assertEqual(hits["total"], 1)
            self.assertEqual(
                hits["records"][0]["text"], "Synthetic exact source passage."
            )
            self.assertEqual(hits["records"][0]["verification"], "machine_extracted")
            self.assertTrue(
                api.upload("sample.txt", b"Synthetic exact source passage.")[
                    "duplicate"
                ]
            )
            initialize_library(root)
            after = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (root / "data").glob("*.sqlite")
            }
            self.assertEqual(before, after)

    def test_explicit_registry_directory_is_read_only(self):
        # REQ-001: Existing archives can select their registry location explicitly.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            initialize_library(root)
            moved = root / "custom-records"
            (root / "data").rename(moved)
            api = ResearchAPI(Store(root, data_dir=moved))
            self.assertEqual(api.documents(), {"documents": []})
            self.assertFalse((root / "data").exists())

    def test_existing_staging_trigger_is_not_duplicated(self):
        # REQ-001: Migration of an earlier staging schema inserts one FTS row.
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "stage.sqlite"
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(
                    """
                    CREATE TABLE records(id TEXT PRIMARY KEY,title TEXT,text TEXT,meta TEXT,
                                         payload TEXT,created_at TEXT,supersedes TEXT);
                    CREATE VIRTUAL TABLE records_fts USING fts5(title,text,meta,
                                         content='records',content_rowid='rowid');
                    CREATE TRIGGER staging_insert AFTER INSERT ON records BEGIN
                        INSERT INTO records_fts(rowid,title,text,meta)
                        VALUES(new.rowid,new.title,new.text,new.meta);
                    END;
                """
                )
            initialize_stage(path)
            with closing(sqlite3.connect(path)) as db, db:
                triggers = db.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' "
                    "AND tbl_name='records' AND sql LIKE '%AFTER INSERT%'"
                ).fetchall()
                self.assertEqual(len(triggers), 1)
                db.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                    ("q1", "title", "unique passage", "", "{}", "2026-01-01", ""),
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM records_fts "
                        "WHERE records_fts MATCH 'unique'"
                    ).fetchone()[0],
                    1,
                )

    def test_migrations_reject_updates_and_unknown_future_schema(self):
        # REQ-001: History remains append-only and newer schemas fail explicitly.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            initialize_library(root)
            with closing(sqlite3.connect(root / "data/quotes.sqlite")) as db, db:
                db.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                    ("q1", "title", "passage", "", "{}", "2026-01-01", ""),
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE records SET text='changed' WHERE id='q1'")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM records WHERE id='q1'")
                db.execute("INSERT INTO schema_migrations(version) VALUES (999)")
            with self.assertRaisesRegex(ValueError, "newer"):
                initialize_library(root)
