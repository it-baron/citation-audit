"""REQ-007: GitHub preparation uses real Git/LFS and only mocks GitHub service."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from citation_audit.connection import configure_connection
from citation_audit.ingestion import initialize_stage
from citation_audit.library import initialize_library


@unittest.skipUnless(
    shutil.which("git") and shutil.which("git-lfs"), "Git and Git LFS required"
)
class GitHubSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.repo = self.base / "target"
        self.repo.mkdir()
        self.git("init", "--initial-branch=main")
        self.git("config", "core.hooksPath", ".git/hooks")
        self.git(
            "remote", "add", "github", "git@github.com:example/private-library.git"
        )
        (self.repo / "docs").mkdir()
        (self.repo / "docs/proposal.docx").write_bytes(b"PK synthetic manuscript")
        (self.repo / "unrelated.txt").write_text("preserve me")
        self.git("add", "unrelated.txt")
        self.config = self.base / "connection.json"
        self.library = self.base / "external"
        self.seed(self.library)
        configure_connection("connect", self.library, self.config)
        self.fakebin = self.base / "bin"
        self.fakebin.mkdir()
        gh = self.fakebin / "gh"
        gh.write_text(
            "#!"
            + sys.executable
            + "\n"
            + """import json, os, sys
args = sys.argv[1:]
if args[:2] == ['auth', 'status']:
    sys.exit(0)
if args[:1] == ['api']:
    endpoint = args[1]
    if endpoint == 'repos/example/private-library':
        print(json.dumps({'private': os.environ.get('TEST_PUBLIC') != '1', 'full_name': 'example/private-library', 'archived': False}))
    elif '/git/ref/tags/' in endpoint:
        print(json.dumps({'object': {'type': 'commit', 'sha': 'a' * 40}}))
    else:
        sys.exit(1)
else:
    sys.exit(1)
"""
        )
        gh.chmod(0o755)
        metadata = self.base / "citation_audit-9.8.7.dist-info"
        metadata.mkdir()
        (metadata / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: citation-audit\nVersion: 9.8.7\nProject-URL: Repository, https://github.com/example/citation-audit\n"
        )
        self.env = {
            **os.environ,
            "PATH": str(self.fakebin) + os.pathsep + os.environ["PATH"],
            "PYTHONPATH": str(self.base)
            + os.pathsep
            + str(Path(__file__).resolve().parents[1]),
        }

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def seed(self, root):
        initialize_library(root)
        original = root / "papers/source.pdf"
        original.parent.mkdir()
        original.write_bytes(b"%PDF-1.4 synthetic registered source\n")
        payload = {
            "id": "ref-file-example",
            "title": "Synthetic source",
            "text": "Source",
            "status": "reported",
            "attributes": {
                "repository_path": "papers/source.pdf",
                "sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
            },
        }
        with closing(sqlite3.connect(root / "data/references.sqlite")) as db, db:
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    payload["id"],
                    payload["title"],
                    payload["text"],
                    "",
                    json.dumps(payload),
                    "2026-01-01",
                    "",
                ),
            )
        (root / "credentials.json").write_text('{"secret":"must not copy"}')
        (root / ".git").mkdir()
        (root / ".git/private-history").write_text("must not copy")

    def command(self, *extra, env=None):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "citation_audit.cli",
                "github",
                "setup",
                "--repository",
                str(self.repo),
                "--document",
                "docs/proposal.docx",
                "--config",
                str(self.config),
                *extra,
            ],
            cwd=self.base,
            env=env or self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.stderr, "", result.stderr)
        return result.returncode, json.loads(result.stdout)

    def tree(self, root):
        return {
            str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*")
            if p.is_file()
        }

    def test_external_snapshot_is_portable_and_switches_connection_last(self):
        # REQ-007: Only registered files are exported; source and Git index are intact.
        original = self.tree(self.library)
        index = (self.repo / ".git/index").read_bytes()
        code, result = self.command()
        self.assertEqual((code, result["status"]), (0, "ready"), result)
        self.assertEqual(self.tree(self.library), original)
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)
        target = self.repo / "citation-library"
        self.assertTrue((target / "papers/source.pdf").is_file())
        self.assertFalse((target / "credentials.json").exists())
        self.assertFalse((target / ".git").exists())
        self.assertEqual(
            json.loads(self.config.read_text())["library_root"], str(target)
        )
        self.assertEqual(result["previous_library_root"], str(self.library))
        self.assertEqual(result["action_ref"], "example/citation-audit@" + "a" * 40)
        workflow = (self.repo / ".github/workflows/citation-audit.yml").read_text()
        self.assertIn("lfs: true", workflow)
        self.assertIn("mode: observe", workflow)
        self.assertEqual(
            self.git(
                "check-attr", "filter", "--", "citation-library/papers/source.pdf"
            ),
            "citation-library/papers/source.pdf: filter: lfs",
        )
        snapshot = self.tree(self.repo)
        code, again = self.command()
        self.assertEqual((code, again["status"]), (0, "ready"), again)
        self.assertEqual(self.tree(self.repo), snapshot)

    def test_in_repository_library_and_active_hooks_path(self):
        # REQ-007: Existing repo library is used in place and active hooks get LFS.
        inside = self.repo / "library"
        self.seed(inside)
        configure_connection("connect", inside, self.config)
        before = self.tree(inside)
        self.git("config", "core.hooksPath", ".githooks")
        code, result = self.command()
        self.assertEqual((code, result["library"]), (0, "library"), result)
        self.assertEqual(self.tree(inside), before)
        self.assertFalse((self.repo / "citation-library").exists())
        self.assertIn(
            'git lfs pre-push "$@"', (self.repo / ".githooks/pre-push").read_text()
        )

    def test_private_target_and_custom_hook_conflicts_fail_before_export(self):
        # REQ-007: Public publication and overwriting custom hooks are never implicit.
        saved = self.config.read_bytes()
        code, result = self.command(env={**self.env, "TEST_PUBLIC": "1"})
        self.assertEqual(code, 2)
        self.assertEqual(result["code"], "private_repository_required")
        hook = self.repo / ".git/hooks/pre-push"
        hook.write_text("#!/bin/sh\necho custom\n")
        hook.chmod(0o755)
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "custom_lfs_hook"))
        self.assertEqual(hook.read_text(), "#!/bin/sh\necho custom\n")
        self.assertEqual(self.config.read_bytes(), saved)
        self.assertFalse((self.repo / "citation-library").exists())

    def test_existing_conflicting_workflow_and_destination_are_preserved(self):
        # REQ-007: Existing artifacts are not replaced to force a successful setup.
        workflow = self.repo / ".github/workflows/citation-audit.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("existing workflow\n")
        code, result = self.command()
        self.assertEqual((code, result["status"]), (2, "blocked"))
        self.assertEqual(workflow.read_text(), "existing workflow\n")
        self.assertFalse((self.repo / "citation-library").exists())
        workflow.unlink()
        destination = self.repo / "citation-library"
        destination.mkdir()
        (destination / "private.txt").write_text("untouched")
        code, result = self.command()
        self.assertEqual(code, 2)
        self.assertEqual((destination / "private.txt").read_text(), "untouched")

    def test_missing_document_and_unportable_source_are_actionable(self):
        # REQ-007: Source path and selected document validation precede durable writes.
        code, result = self.command("--document", "../outside.docx")
        self.assertEqual(code, 2)
        with (
            closing(sqlite3.connect(self.library / "data/references.sqlite")) as db,
            db,
        ):
            payload = {
                "id": "ref-file-absolute",
                "title": "Absolute",
                "text": "source",
                "status": "reported",
                "attributes": {"local_path": str(self.library / "papers/source.pdf")},
            }
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    payload["id"],
                    "Absolute",
                    "source",
                    "",
                    json.dumps(payload),
                    "2026-01-01",
                    "",
                ),
            )
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "unportable_source_path"))
        self.assertFalse((self.repo / "citation-library").exists())

    def test_external_live_wal_and_staged_upload_are_captured(self):
        # REQ-007: Read-only backup captures committed WAL rows and registered uploads.
        database = self.library / "data/references.sqlite"
        writer = sqlite3.connect(database)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        source = self.library / "papers/new.pdf"
        source.write_bytes(b"%PDF-1.4 newly registered WAL source")
        payload = {
            "id": "ref-file-wal",
            "title": "WAL",
            "text": "WAL source",
            "status": "reported",
            "attributes": {
                "repository_path": "papers/new.pdf",
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            },
        }
        writer.execute(
            "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
            (payload["id"], "WAL", "source", "", json.dumps(payload), "2026-01-01", ""),
        )
        writer.commit()
        original_database = database.read_bytes()
        original_wal = Path(str(database) + "-wal").read_bytes()
        stage = self.library / "research/uploads/index.sqlite"
        initialize_stage(stage)
        upload = stage.parent / "source.txt"
        upload.write_text("Synthetic uploaded source")
        upload_sha = hashlib.sha256(upload.read_bytes()).hexdigest()
        uploaded = {
            "id": "ref-upload-test",
            "title": "Upload",
            "text": "Upload",
            "status": "reported",
            "count": 0,
            "attributes": {
                "repository_path": "research/uploads/source.txt",
                "sha256": upload_sha,
            },
        }
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?)",
                (uploaded["id"], upload_sha, json.dumps(uploaded), "2026-01-01"),
            )
        code, result = self.command()
        self.assertEqual((code, result["status"]), (0, "ready"), result)
        exported = self.repo / "citation-library"
        with closing(sqlite3.connect(exported / "data/references.sqlite")) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM records").fetchone()[0], 2
            )
        self.assertEqual(database.read_bytes(), original_database)
        self.assertEqual(Path(str(database) + "-wal").read_bytes(), original_wal)
        self.assertEqual(
            (exported / "research/uploads/source.txt").read_bytes(), upload.read_bytes()
        )
        self.assertIn(
            "citation-library/research/uploads/index.sqlite", result["lfs_paths"]
        )

    def test_ambiguous_remote_and_source_symlink_escape_preserve_selection(self):
        # REQ-007: No guessed target repository or escaped registered file is exported.
        before = self.config.read_bytes()
        self.git("remote", "rename", "github", "origin")
        self.git("remote", "add", "other", "git@github.com:someone/another.git")
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "github_remote_ambiguous"))
        self.git("remote", "rename", "origin", "github")
        source = self.library / "papers/source.pdf"
        outside = self.base / "outside.pdf"
        source.rename(outside)
        source.symlink_to(outside)
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "source_unavailable"))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse((self.repo / "citation-library").exists())

    def test_multiple_documents_destination_override_and_existing_attributes(self):
        # REQ-007: Exact registered paths extend attributes without broad wildcard rules.
        (self.repo / "docs/second.docx").write_bytes(b"PK synthetic second manuscript")
        attributes = self.repo / ".gitattributes"
        attributes.write_text("*.txt text eol=lf\n")
        code, result = self.command(
            "--document", "docs/second.docx", "--destination", "evidence/library"
        )
        self.assertEqual((code, result["library"]), (0, "evidence/library"), result)
        self.assertTrue(attributes.read_text().startswith("*.txt text eol=lf\n"))
        self.assertNotIn("*.pdf", attributes.read_text())
        workflow = (self.repo / ".github/workflows/citation-audit.yml").read_text()
        self.assertIn("docs/second.docx", workflow)
        self.assertIn("document-2.json", workflow)
        self.assertTrue(
            all(".git/hooks" not in command for command in result["next_commands"])
        )

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "Root bypasses permission bits"
    )
    def test_output_permissions_fail_before_snapshot_and_keep_connection(self):
        # REQ-007: Read-only output directories do not cause partial durable preparation.
        directory = self.repo / ".github"
        directory.mkdir()
        directory.chmod(0o555)
        self.addCleanup(directory.chmod, 0o755)
        before = self.config.read_bytes()
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "output_not_writable"))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse((self.repo / "citation-library").exists())

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "Root bypasses permission bits"
    )
    def test_configuration_save_failure_keeps_external_connection(self):
        # REQ-007: Active selection changes only after every preparation step succeeds.
        directory = self.base / "settings"
        directory.mkdir()
        self.config.rename(directory / "connection.json")
        self.config = directory / "connection.json"
        before = self.config.read_bytes()
        directory.chmod(0o555)
        self.addCleanup(directory.chmod, 0o755)
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "connection_save_failed"))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertTrue(result["created_paths"])
        self.assertTrue((self.library / "papers/source.pdf").is_file())

    def test_selected_manuscripts_are_in_explicit_staging_commands(self):
        # REQ-007: New untracked manuscripts must be included in the future CI commit.
        code, result = self.command()
        self.assertEqual(code, 0, result)
        self.assertIn("docs/proposal.docx", result["next_commands"][0])

    def test_refresh_after_plugin_import_keeps_manifest_history_and_tracks_new_pdf(
        self,
    ):
        # REQ-007: The next real import can refresh LFS without replacing prior manifests.
        from citation_audit.api import ResearchAPI
        from citation_audit.store import Store
        from examples.create_demo import create_demo

        code, first = self.command()
        self.assertEqual(code, 0, first)
        manifest = self.repo / ".citation-audit/library-setup.json"
        original_manifest = manifest.read_bytes()
        demo = self.base / "demo"
        create_demo(demo)
        active = Path(first["active_library_root"])
        imported = ResearchAPI(Store(active)).upload(
            "next.pdf", (demo / "source.pdf").read_bytes()
        )
        self.assertFalse(imported["duplicate"])
        code, refreshed = self.command()
        self.assertEqual(code, 0, refreshed)
        self.assertEqual(manifest.read_bytes(), original_manifest)
        self.assertTrue(
            (self.repo / ".citation-audit/library-setup-0002.json").exists()
        )
        self.assertTrue(
            any(
                "uploads/" in path and path.endswith(".pdf")
                for path in refreshed["lfs_paths"]
            )
        )
        before = self.tree(self.repo)
        self.assertEqual(self.command()[0], 0)
        self.assertEqual(self.tree(self.repo), before)

    def test_nested_attribute_reset_fails_before_durable_target_changes(self):
        # REQ-007: A nested !filter override is found before snapshots/hooks/config writes.
        directory = self.repo / "exports"
        directory.mkdir()
        (directory / ".gitattributes").write_text("**/*.pdf !filter\n")
        before = self.tree(self.repo)
        connection = self.config.read_bytes()
        code, result = self.command("--destination", "exports/citation-library")
        self.assertEqual((code, result["code"]), (2, "lfs_attribute_conflict"))
        self.assertEqual(self.tree(self.repo), before)
        self.assertEqual(self.config.read_bytes(), connection)

    def test_internal_symlink_sources_databases_and_documents_are_not_portable(self):
        # REQ-007: A Git checkout must contain source bytes, not a dangling symlink.
        inside = self.repo / "evidence"
        self.seed(inside)
        configure_connection("connect", inside, self.config)
        for original in (
            inside / "papers/source.pdf",
            inside / "data/quotes.sqlite",
            self.repo / "docs/proposal.docx",
        ):
            with self.subTest(path=original.name):
                target = original.with_name("actual-" + original.name)
                original.rename(target)
                original.symlink_to(target.name)
                code, result = self.command()
                self.assertEqual(code, 2, result)
                self.assertIn("symlink", result["code"])
                self.assertFalse(
                    (self.repo / ".github/workflows/citation-audit.yml").exists()
                )
                original.unlink()
                target.rename(original)

    def test_ignored_selected_inputs_fail_before_writing_without_ignore_changes(self):
        # REQ-007: Emitted staging commands must not silently omit ignored databases.
        ignore = self.repo / ".gitignore"
        ignore.write_text("*.sqlite\n")
        before = self.tree(self.repo)
        config = self.config.read_bytes()
        code, result = self.command()
        self.assertEqual((code, result["code"]), (2, "selected_path_ignored"))
        self.assertEqual(self.tree(self.repo), before)
        self.assertEqual(self.config.read_bytes(), config)


if __name__ == "__main__":
    unittest.main()
