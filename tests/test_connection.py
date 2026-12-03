"""REQ-006: Explicit library onboarding preserves source data and prior selection."""

import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from citation_audit.connection import (
    ConnectionReady,
    SetupRequired,
    configure_connection,
    default_connection_path,
    get_connection_status,
    resolve_connection,
)
from citation_audit.library import initialize_library


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.config = self.base / "settings" / "connection.json"
        self.library = self.base / "library"

    def snapshot(self, root):
        return {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*")
            if path.is_file()
        }

    def test_missing_setup_never_uses_current_directory(self):
        # REQ-006: No implicit current-directory library or configuration write.
        result = resolve_connection(self.config)
        self.assertIsInstance(result, SetupRequired)
        self.assertEqual(result.code, "connection_missing")
        self.assertFalse(self.config.exists())
        self.assertTrue(result.actions)
        with patch("pathlib.Path.home", return_value=self.base):
            self.assertEqual(
                default_connection_path(),
                self.base / ".config/citation-audit/connection.json",
            )

    def test_create_in_new_directory_and_read_status(self):
        # REQ-006: A library and connection work outside any Git repository.
        result = configure_connection("create", self.library, self.config)
        self.assertIsInstance(result, ConnectionReady)
        self.assertEqual(result.action, "created")
        self.assertEqual(result.connection.data_dir, self.library / "data")
        self.assertEqual(
            json.loads(self.config.read_text()),
            {
                "schema_version": 1,
                "library_root": str(self.library),
                "registry_data": "data",
            },
        )
        self.assertEqual(get_connection_status(self.config)["status"], "ready")
        self.assertFalse((self.library / ".git").exists())
        for path in (self.library / "data").glob("*.sqlite"):
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM records").fetchone()[0], 0
                )

    def test_create_accepts_existing_empty_directory_but_refuses_nonempty(self):
        # REQ-006: Creation cannot adopt existing documents or overwrite data.
        self.library.mkdir()
        self.assertIsInstance(
            configure_connection("create", self.library, self.config), ConnectionReady
        )
        before = self.snapshot(self.library)
        config_bytes = self.config.read_bytes()
        result = configure_connection("create", self.library, self.config)
        self.assertIsInstance(result, SetupRequired)
        self.assertEqual(result.code, "destination_not_empty")
        self.assertEqual(self.snapshot(self.library), before)
        self.assertEqual(self.config.read_bytes(), config_bytes)

    def test_connect_preserves_readonly_database_and_documents(self):
        # REQ-006: Connect performs only read-only validation, no initialization.
        initialize_library(self.library)
        (self.library / "source.txt").write_text("Synthetic original source")
        before = self.snapshot(self.library)
        for path in (self.library / "data").glob("*.sqlite"):
            path.chmod(0o444)
        with patch(
            "citation_audit.connection.initialize_library",
            side_effect=AssertionError("connect must not initialize"),
        ):
            result = configure_connection("connect", self.library, self.config)
            status = resolve_connection(self.config)
        self.assertIsInstance(result, ConnectionReady)
        self.assertIsInstance(status, ConnectionReady)
        self.assertEqual(self.snapshot(self.library), before)
        self.assertFalse((self.library / "research").exists())

    def test_unique_nested_registry_and_policy_disambiguation(self):
        # REQ-006: Discovery is deterministic and ambiguous choices need a policy.
        initialize_library(self.library)
        nested = self.library / "registries" / "archive" / "data"
        nested.parent.mkdir(parents=True)
        (self.library / "data").rename(nested)
        result = configure_connection("connect", self.library, self.config)
        self.assertEqual(result.connection.registry_data, "registries/archive/data")
        initialize_library(self.library)
        before = self.config.read_bytes()
        result = configure_connection("connect", self.library, self.config)
        self.assertIsInstance(result, SetupRequired)
        self.assertEqual(result.code, "ambiguous_library")
        self.assertEqual(set(result.candidates), {"data", "registries/archive/data"})
        self.assertEqual(self.config.read_bytes(), before)
        policy = self.base / "policy.json"
        policy.write_text(json.dumps({"registry_data": "registries/archive/data"}))
        result = configure_connection("connect", self.library, self.config, policy)
        self.assertIsInstance(result, ConnectionReady)
        self.assertEqual(result.connection.registry_data, "registries/archive/data")

    def test_bad_library_schema_and_future_version_preserve_config(self):
        # REQ-006: Corrupt, incomplete and future-schema libraries cannot be adopted.
        configure_connection("create", self.library, self.config)
        before = self.config.read_bytes()
        for scenario in ("corrupt", "missing", "future", "no_fts"):
            candidate = self.base / scenario
            initialize_library(candidate)
            db_path = candidate / "data/quotes.sqlite"
            if scenario == "corrupt":
                db_path.write_bytes(b"not a SQLite database")
            elif scenario == "missing":
                db_path.unlink()
            else:
                with closing(sqlite3.connect(db_path)) as db, db:
                    if scenario == "future":
                        db.execute("INSERT INTO schema_migrations VALUES (999)")
                    else:
                        db.execute("DROP TABLE records_fts")
            with self.subTest(scenario=scenario):
                result = configure_connection("connect", candidate, self.config)
                self.assertIsInstance(result, SetupRequired)
                self.assertEqual(self.config.read_bytes(), before)
                self.assertTrue(result.actions)

    def test_malformed_and_unsupported_configuration_has_actionable_status(self):
        # REQ-006: Invalid persisted configuration is never silently adopted.
        self.config.parent.mkdir()
        base = {
            "schema_version": 1,
            "library_root": str(self.library),
            "registry_data": "data",
        }
        values = [
            "{",
            "[]",
            json.dumps({**base, "schema_version": 2}),
            json.dumps({**base, "schema_version": True}),
            json.dumps({**base, "registry_data": "../other"}),
            json.dumps({**base, "library_root": "relative"}),
            json.dumps({**base, "extra": "field"}),
        ]
        for value in values:
            with self.subTest(value=value):
                self.config.write_text(value)
                result = resolve_connection(self.config)
                self.assertIsInstance(result, SetupRequired)
                self.assertTrue(result.message)
                self.assertEqual(self.config.read_text(), value)

    def test_registry_symlink_outside_library_and_database_symlink_are_rejected(self):
        # REQ-006: Validation stays within the selected library root.
        outside = self.base / "outside"
        initialize_library(outside)
        self.library.mkdir()
        (self.library / "data").symlink_to(outside / "data", target_is_directory=True)
        result = configure_connection("connect", self.library, self.config)
        self.assertIsInstance(result, SetupRequired)
        (self.library / "data").unlink()
        shutil.copytree(outside / "data", self.library / "data")
        target = self.library / "data/quotes.sqlite"
        target.unlink()
        target.symlink_to(outside / "data/quotes.sqlite")
        self.assertIsInstance(
            configure_connection("connect", self.library, self.config), SetupRequired
        )
        self.assertFalse(self.config.exists())

    def test_atomic_save_failure_preserves_previous_configuration(self):
        # REQ-006: Failed connection persistence must not clear the old selection.
        configure_connection("create", self.library, self.config)
        previous = self.config.read_bytes()
        candidate = self.base / "second"
        initialize_library(candidate)
        with patch(
            "citation_audit.connection.os.replace",
            side_effect=PermissionError("write denied"),
        ):
            result = configure_connection("connect", candidate, self.config)
        self.assertIsInstance(result, SetupRequired)
        self.assertEqual(self.config.read_bytes(), previous)
        self.assertEqual(list(self.config.parent.iterdir()), [self.config])

    def test_missing_paths_wrong_mode_policy_and_removed_library_are_explicit(self):
        # REQ-006: Setup failures are machine readable without state changes.
        self.assertIsInstance(
            configure_connection("connect", self.library, self.config), SetupRequired
        )
        self.assertIsInstance(
            configure_connection("invalid", self.library, self.config), SetupRequired
        )
        self.assertIsInstance(
            configure_connection(
                "create", self.library, self.config, self.base / "policy.json"
            ),
            SetupRequired,
        )
        self.assertFalse(self.library.exists())
        configure_connection("create", self.library, self.config)
        shutil.rmtree(self.library)
        self.assertIsInstance(resolve_connection(self.config), SetupRequired)

    def test_legacy_schema_without_migration_table_is_supported_readonly(self):
        # REQ-006: Shape-compatible earlier registries need no migration on connect.
        initialize_library(self.library)
        for path in (self.library / "data").glob("*.sqlite"):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("DROP TABLE schema_migrations")
        before = self.snapshot(self.library)
        result = configure_connection("connect", self.library, self.config)
        self.assertIsInstance(result, ConnectionReady)
        self.assertEqual(before, self.snapshot(self.library))

    def test_config_cannot_write_into_selected_library(self):
        # REQ-006: Even an explicit config must not replace selected library files.
        initialize_library(self.library)
        before = self.snapshot(self.library)
        for config in (
            self.library / "connection.json",
            self.library / "data/quotes.sqlite",
        ):
            result = configure_connection("connect", self.library, config)
            self.assertIsInstance(result, SetupRequired)
            self.assertEqual(result.code, "config_inside_library")
        self.assertEqual(before, self.snapshot(self.library))

    def test_file_destination_and_oversize_configuration_are_rejected(self):
        # REQ-006: Files cannot be adopted as directories and input size is bounded.
        self.library.write_text("untouched source")
        result = configure_connection("create", self.library, self.config)
        self.assertIsInstance(result, SetupRequired)
        self.assertEqual(self.library.read_text(), "untouched source")
        self.config.parent.mkdir()
        self.config.write_bytes(b" " * (64 * 1024 + 1))
        self.assertEqual(
            resolve_connection(self.config).code, "invalid_connection_config"
        )


if __name__ == "__main__":
    unittest.main()
