"""REQ-006: Real setup CLI works in non-Git directories and returns JSON status."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from citation_audit.library import initialize_library


class SetupCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.config = self.root / "configuration" / "connection.json"
        self.library = self.root / "library with spaces"

    def command(self, *args):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "citation_audit.cli",
                "setup",
                *map(str, args),
                "--config",
                str(self.config),
            ],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.stderr, "", result.stderr)
        return result.returncode, json.loads(result.stdout)

    def test_create_and_connect_with_status_outside_git(self):
        # REQ-006: Both onboarding paths work through the actual CLI entrypoint.
        code, missing = self.command("status")
        self.assertEqual((code, missing["status"]), (2, "setup_required"))
        code, created = self.command("create", self.library)
        self.assertEqual((code, created["action"]), (0, "created"))
        code, status = self.command("status")
        self.assertEqual((code, status["library_root"]), (0, str(self.library)))
        existing = self.root / "existing collection"
        initialize_library(existing)
        code, connected = self.command("connect", existing)
        self.assertEqual((code, connected["action"]), (0, "connected"))
        self.assertEqual(connected["library_root"], str(existing))
        self.assertFalse((existing / ".git").exists())

    def test_failed_setup_preserves_earlier_selection(self):
        # REQ-006: Failure emits JSON and leaves the prior connection usable.
        self.command("create", self.library)
        before = self.config.read_bytes()
        code, result = self.command("connect", self.root / "absent")
        self.assertEqual((code, result["status"]), (2, "setup_required"))
        self.assertTrue(result["actions"])
        self.assertEqual(self.config.read_bytes(), before)
        code, result = self.command("create", self.library)
        self.assertEqual((code, result["code"]), (2, "destination_not_empty"))
        self.assertEqual(self.command("status")[1]["library_root"], str(self.library))

    def test_policy_selects_nested_registry_amid_ambiguity(self):
        # REQ-006: Explicit policy resolves ambiguous candidates across CLI boundary.
        initialize_library(self.library)
        nested = self.library / "registries" / "second"
        initialize_library(nested)
        code, ambiguous = self.command("connect", self.library)
        self.assertEqual((code, ambiguous["code"]), (2, "ambiguous_library"))
        policy = self.root / "selection.json"
        policy.write_text('{"registry_data":"registries/second/data"}')
        code, selected = self.command("connect", self.library, "--policy", policy)
        self.assertEqual(
            (code, selected["registry_data"]), (0, "registries/second/data")
        )
        self.assertEqual(self.command("status")[0], 0)

    def test_malformed_config_and_policy_are_json_errors(self):
        # REQ-006: Bad persisted JSON and invalid policy never leak a traceback.
        self.config.parent.mkdir()
        self.config.write_text("{")
        code, result = self.command("status")
        self.assertEqual((code, result["code"]), (2, "invalid_connection_config"))
        initialize_library(self.library)
        policy = self.root / "invalid-policy.json"
        policy.write_text('{"registry_data":"../outside"}')
        code, result = self.command("connect", self.library, "--policy", policy)
        self.assertEqual((code, result["status"]), (2, "setup_required"))
        self.assertEqual(self.config.read_text(), "{")


if __name__ == "__main__":
    unittest.main()
