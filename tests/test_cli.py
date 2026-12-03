"""REQ-002/REQ-003: real CLI behavior and report preservation."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.create_demo import create_demo


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.library = self.root / "library"
        self.policy = self.root / "policy.json"
        self.policy.write_text('{"schema_version":1}', encoding="utf-8")

    def command(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "citation_audit.cli", *map(str, args)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def initialize_demo(self):
        create_demo(self.root / "demo")
        result = self.command("init", self.library)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.command(
            "import",
            self.root / "demo/source.pdf",
            "--library",
            self.library,
            "--title",
            "A synthetic study of shared checks",
            "--authors",
            "Example Researcher",
            "--year",
            "2026",
            "--doi",
            "10.1234/citation-audit-demo",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def audit(self, document, output):
        return self.command(
            "check",
            document,
            "--library",
            self.library,
            "--policy",
            self.policy,
            "--output",
            output,
        )

    def test_exact_quote_and_changed_quote_have_distinct_exit_codes(self):
        """REQ-002: real imported source distinguishes a verbatim quote from negation."""
        self.initialize_demo()
        good = self.audit(self.root / "demo/good.docx", self.root / "good.json")
        self.assertEqual(good.returncode, 0, good.stderr + good.stdout)
        bad = self.audit(self.root / "demo/bad.docx", self.root / "bad.json")
        self.assertEqual(bad.returncode, 1, bad.stderr + bad.stdout)
        for name in ("good", "bad"):
            report = json.loads((self.root / (name + ".json")).read_text())
            self.assertTrue(report["paragraphs"])
            self.assertTrue((self.root / (name + ".html")).is_file())
        self.assertNotIn("Shared checking routines", good.stdout + bad.stdout)

    def test_existing_reports_are_preserved(self):
        """REQ-003: requesting an existing report never replaces prior evidence."""
        self.initialize_demo()
        output = self.root / "existing.json"
        output.write_text("previous evidence", encoding="utf-8")
        result = self.audit(self.root / "demo/good.docx", output)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(output.read_text(), "previous evidence")

    def test_invalid_policy_is_operational_error(self):
        """REQ-002: malformed policy never produces a passing citation result."""
        self.policy.write_text('{"unknown_rule":true}', encoding="utf-8")
        result = self.audit(self.root / "missing.docx", self.root / "report.json")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "report.json").exists())

    def test_missing_document_is_operational_error(self):
        """REQ-002: absent input is reported distinctly from citation errors."""
        self.assertEqual(self.command("init", self.library).returncode, 0)
        result = self.audit(self.root / "missing.docx", self.root / "report.json")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_help_requires_no_library(self):
        """REQ-003: entrypoint discovery works before library initialization."""
        result = self.command("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("check", result.stdout)

    def test_context_returns_literal_source_and_detects_changed_bytes(self):
        """REQ-004: LLM context is bound to the exact source version."""
        from citation_audit.store import Store

        self.initialize_demo()
        store = Store(self.library)
        source = store.documents()[0]
        quote = store.search("", source=source.id).records[0]
        args = ("context", quote.id, "--library", self.library, "--policy", self.policy)
        first = self.command(*args)
        self.assertEqual(first.returncode, 0, first.stderr)
        packet = json.loads(first.stdout)
        self.assertEqual(packet["status"], "ready")
        self.assertEqual(packet["selected"]["text"], quote.text)
        self.assertTrue(packet["source"]["source_hash_matches"])
        (self.library / source.path).write_bytes(b"changed source bytes")
        changed = self.command(*args)
        self.assertEqual(changed.returncode, 1, changed.stderr)
        self.assertNotEqual(json.loads(changed.stdout)["status"], "ready")

    def test_unknown_context_is_explicit_error(self):
        """REQ-004: a nonexistent quotation cannot produce invented context."""
        self.assertEqual(self.command("init", self.library).returncode, 0)
        result = self.command("context", "missing-quote", "--library", self.library)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
