"""MCP transport and reference-audit tests against real temporary archive files."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from xml.sax.saxutils import escape

from citation_audit.mcp_server import Server
from citation_audit.reference_audit import (
    Reference,
    audit_references,
    citation_parts,
    identities,
    metadata_match,
    parse_document,
)


class McpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.data.mkdir(parents=True)
        for kind in ("references", "publications", "quotes"):
            with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
                db.execute(
                    "CREATE TABLE records(id TEXT PRIMARY KEY,payload TEXT,supersedes TEXT)"
                )
        source = b"source-version-one"
        (self.root / "paper.pdf").write_bytes(source)
        sha = hashlib.sha256(source).hexdigest()
        self.append(
            "references",
            "ref-file-source",
            {
                "canonical_url": "https://doi.org/10.1234/test",
                "repository_path": "paper.pdf",
                "sha256": sha,
            },
        )
        self.append(
            "publications",
            "pub-source",
            {"canonical_url": "https://doi.org/10.1234/test"},
            ["ref-file-source"],
        )
        self.append(
            "quotes", "quote-1", {"sha256": sha, "pdf_page": 2}, ["ref-file-source"]
        )
        self.document = self.root / "proposal.docx"
        self.make_docx(
            self.document,
            (
                "Proposal",
                "First [1, PDF p. 2; 2]. Repeated [1-2].",
                "References",
                "[1] A. Author. Test. https://doi.org/10.1234/test",
                "[2] B. Author. Missing. https://arxiv.org/abs/2601.12345v2",
            ),
        )

    def tearDown(self):
        self.temporary.cleanup()

    def append(self, kind, identifier, attributes, sources=()):
        row = {
            "id": identifier,
            "status": "verified",
            "supersedes": "",
            "attributes": attributes,
            "sources": list(sources),
            "links": [],
        }
        with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
            db.execute(
                "INSERT INTO records VALUES (?,?,?)", (identifier, json.dumps(row), "")
            )

    def make_docx(self, path, paragraphs):
        body = "".join(
            "<w:p><w:r><w:t>" + escape(text) + "</w:t></w:r></w:p>"
            for text in paragraphs
        )
        xml = (
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            + body
            + "</w:body></w:document>"
        )
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", xml)

    def test_ranges_pinpoints_and_repeated_markers_count_independently(self):
        # REQ-002: Parse each use without treating page numbers as references.
        self.assertEqual(
            citation_parts("[1, PDF pp. 2-3; 2, manuscript p. 6]"),
            ((1, "PDF pp. 2-3"), (2, "manuscript p. 6")),
        )
        refs, cites, unknown = parse_document(
            (
                "Same [1]. Again [1].",
                "References",
                "[1] Paper https://doi.org/10.1234/X",
            )
        )
        self.assertEqual([c.marker_index for c in cites], [1, 2])
        self.assertEqual(len(refs), 1)
        self.assertFalse(unknown)
        self.assertEqual(
            identities("https://arxiv.org/pdf/2601.12345v2.pdf"), ("arxiv:2601.12345",)
        )

    def test_named_locators_continue_the_same_reference_across_semicolon(self):
        # REQ-002: Multiple section locators do not drop a valid bibliography use.
        marker = (
            "[6, Introduction, para. 2; Why AI Makes Skillstashing Tempting, para. 1]"
        )
        self.assertEqual(
            citation_parts(marker),
            (
                (
                    6,
                    "Introduction, para. 2; Why AI Makes Skillstashing Tempting, para. 1",
                ),
            ),
        )
        refs, cites, unknown = parse_document(
            (
                "Context " + marker,
                "References",
                "[6] Article https://example.test/article",
            )
        )
        self.assertEqual(len(cites), 1)
        self.assertEqual(cites[0].reference, 6)
        self.assertTrue(cites[0].pinpoint)
        self.assertFalse(unknown)

    def test_actual_registry_identity_hash_and_pinpoint_coverage(self):
        # REQ-002: Audit current bytes and actual locators; missing sources never pass.
        result = audit_references(self.root, "proposal.docx")
        self.assertEqual(result["bibliography_count"], 2)
        self.assertEqual(result["citation_markers"], 2)
        self.assertEqual(result["source_uses"], 4)
        self.assertEqual(result["uses_with_pinpoints"], 1)
        self.assertEqual(result["uses_without_pinpoints"], 3)
        self.assertEqual(result["references_registered"], 1)
        self.assertEqual(result["references_with_hash_verified_text"], 1)
        # REQ-003: Public audits cannot reuse private proposal-specific evidence.
        self.assertNotIn("known_excerpt_audit", result)
        (self.root / "paper.pdf").write_bytes(b"changed")
        changed = audit_references(self.root, "proposal.docx")
        self.assertEqual(changed["references_with_hash_verified_text"], 0)
        self.assertFalse(changed["references"][0]["source_versions"][0]["hash_matches"])

    def test_image_assets_are_not_reported_as_document_versions(self):
        # REQ-002: An extracted figure is not a missing or corrupted source PDF.
        self.append(
            "references",
            "ref-image-figure",
            {
                "canonical_url": "https://doi.org/10.1234/test",
                "asset_path": "images/figure.png",
                "sha256": "figure-hash",
            },
        )
        result = audit_references(self.root, "proposal.docx")
        versions = result["references"][0]["source_versions"]
        self.assertEqual([v["reference_id"] for v in versions], ["ref-file-source"])
        self.assertTrue(versions[0]["hash_matches"])

    def test_metadata_fallback_requires_title_year_and_author(self):
        # REQ-002: Missing DOI metadata cannot become an unlabelled fuzzy match.
        reference = Reference(
            1, '[1] H. A. Simon, "A behavioral model of rational choice," 1955.', ()
        )
        row = {
            "title": "A behavioral model of rational choice",
            "attributes": {"date": "1955", "authors": ["H. A. Simon"]},
        }
        self.assertTrue(metadata_match(reference, row))
        self.assertFalse(
            metadata_match(
                reference,
                {
                    "title": row["title"],
                    "attributes": {"date": "1956", "authors": ["H. A. Simon"]},
                },
            )
        )
        self.assertFalse(
            metadata_match(
                reference,
                {
                    "title": row["title"],
                    "attributes": {"date": "1955", "authors": ["Other Author"]},
                },
            )
        )

    def test_protocol_lifecycle_and_argument_errors(self):
        # REQ-001: Eight tools retain initialization, schema bounds and read/write hints.
        server = Server(self.root)
        self.assertEqual(
            server.receive({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[
                "error"
            ]["code"],
            -32002,
        )
        reply = server.receive(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            }
        )
        self.assertEqual(reply["result"]["protocolVersion"], "2025-11-25")
        self.assertIsNone(
            server.receive({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        tools = server.receive({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})[
            "result"
        ]["tools"]
        self.assertEqual(len(tools), 8)
        self.assertEqual(sum(not t["annotations"]["readOnlyHint"] for t in tools), 1)
        bad = server.receive(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "search_quotes", "arguments": {"size": 0}},
            }
        )
        self.assertEqual(bad["error"]["code"], -32602)

    def test_real_stdio_initialize_list_call_and_tool_error(self):
        # REQ-001: Eight tools retain real process and newline JSON-RPC transport.
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "integration", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "audit_references",
                    "arguments": {"document_path": "proposal.docx"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "audit_references",
                    "arguments": {"document_path": "../missing.docx"},
                },
            },
        ]
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "citation_audit.mcp_server",
                "--root",
                str(self.root),
            ],
            input="".join(json.dumps(m) + "\n" for m in messages),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4])
        self.assertEqual(len(replies[1]["result"]["tools"]), 8)
        self.assertEqual(replies[2]["result"]["structuredContent"]["source_uses"], 4)
        self.assertFalse(replies[2]["result"]["isError"])
        self.assertTrue(replies[3]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
