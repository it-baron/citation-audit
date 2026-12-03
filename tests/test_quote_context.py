"""REQ-004: Context follows the selected source and retains literal evidence."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from citation_audit.api import ResearchAPI
from citation_audit.library import initialize_library
from citation_audit.store import Store


class QuoteContextTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        initialize_library(self.root)
        self.source_bytes = b"%PDF-1.4 Synthetic source bytes."
        (self.root / "paper.pdf").write_bytes(self.source_bytes)
        self.sha = hashlib.sha256(self.source_bytes).hexdigest()
        self.add(
            "references", "ref-file-source", "Synthetic paper", (), page=0, block=0
        )
        self.add(
            "publications",
            "pub-source",
            "Full bibliography.",
            ("ref-file-source",),
            page=0,
            block=0,
        )
        # Deliberately append out of source order.
        for identifier, text, page, block in (
            ("q-last", "Last paragraph.", 2, 2),
            ("q-selected", "Exact selected passage.", 1, 2),
            ("q-first", "First paragraph.", 1, 1),
            ("q-next", "Next page paragraph.", 2, 1),
        ):
            self.add(
                "quotes", identifier, text, ("ref-file-source",), page=page, block=block
            )
        self.api = ResearchAPI(Store(self.root))

    def tearDown(self):
        self.temporary.cleanup()

    def add(
        self,
        kind,
        identifier,
        text,
        sources,
        *,
        page=1,
        block=1,
        sha=None,
        path="paper.pdf",
        **attributes,
    ):
        row = {
            "id": identifier,
            "title": "Synthetic paper",
            "text": text,
            "sources": list(sources),
            "status": "verified",
            "supersedes": "",
            "locator": f"PDF page {page}; block {block}",
            "attributes": {
                "repository_path": path,
                "pdf_page": page,
                "sha256": self.sha if sha is None else sha,
                "full_citation": "A. Example (2026). Synthetic paper.",
                "canonical_url": "https://doi.org/10.1234/example",
                "transcription_verified": True,
                **attributes,
            },
        }
        with (
            closing(sqlite3.connect(self.root / "data" / (kind + ".sqlite"))) as db,
            db,
        ):
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    identifier,
                    "Synthetic paper",
                    text,
                    "",
                    json.dumps(row),
                    "2026-01-01",
                    "",
                ),
            )

    def test_selected_literal_and_neighbors_follow_pages_blocks_not_insert_order(self):
        # REQ-004: The complete literal passage has source identity and nearby evidence.
        result = self.api.get_quote_context("q-selected")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["selected"]["text"], "Exact selected passage.")
        self.assertEqual([p["quote_id"] for p in result["preceding"]], ["q-first"])
        self.assertEqual(
            [p["quote_id"] for p in result["following"]], ["q-next", "q-last"]
        )
        self.assertTrue(result["source"]["source_hash_matches"])
        self.assertTrue(result["source"]["passage_hash_matches"])
        self.assertEqual(result["source"]["actual_sha256"], self.sha)
        self.assertEqual(result["source"]["pdf_url"], "/files/ref-file-source#page=1")
        self.assertEqual(result["source"]["url"], "https://doi.org/10.1234/example")
        self.assertFalse(result["coverage"]["text_truncated"])
        self.assertEqual(result["coverage"]["full_source_coverage"], "unknown")

    def test_first_last_and_zero_window_are_explicit(self):
        # REQ-004: Window boundaries never wrap or fabricate text.
        self.assertEqual(self.api.get_quote_context("q-first")["preceding"], [])
        self.assertEqual(self.api.get_quote_context("q-last")["following"], [])
        zero = self.api.get_quote_context("q-selected", 0)
        self.assertEqual(zero["preceding"] + zero["following"], [])
        self.assertTrue(zero["coverage"]["window_limited"])
        self.assertEqual(
            self.api.get_quote_context("q-selected", 10)["coverage"][
                "requested_surrounding"
            ],
            10,
        )

    def test_duplicate_text_does_not_change_selected_id_or_source(self):
        # REQ-004: Resolve by ID, never by a text search that can change attribution.
        self.add("references", "ref-file-other", "Other paper", (), path="other.pdf")
        self.add(
            "quotes",
            "q-duplicate",
            "Exact selected passage.",
            ("ref-file-other",),
            path="other.pdf",
        )
        result = self.api.get_quote_context("q-selected")
        self.assertEqual(result["selected"]["quote_id"], "q-selected")
        self.assertEqual(result["source"]["id"], "ref-file-source")
        self.assertNotIn("q-duplicate", [r["quote_id"] for r in result["following"]])

    def test_ambiguous_source_and_image_descriptions_are_not_mixed(self):
        # REQ-004: Ambiguous attribution and figures cannot become neighboring quotes.
        self.add("references", "ref-file-other", "Other paper", ())
        self.add(
            "quotes",
            "q-ambiguous",
            "Ambiguous passage.",
            ("ref-file-source", "ref-file-other"),
        )
        result = self.api.get_quote_context("q-ambiguous")
        self.assertEqual(result["status"], "source_ambiguous")
        self.assertEqual(result["preceding"] + result["following"], [])
        self.assertEqual(len(result["source_candidates"]), 2)
        self.add(
            "quotes",
            "quote-image-example",
            "This is a figure description.",
            ("ref-file-source",),
            asset_path="figure.png",
        )
        with self.assertRaisesRegex(ValueError, "Image"):
            self.api.get_quote_context("quote-image-example")
        selected = self.api.get_quote_context("q-selected")
        self.assertEqual(selected["coverage"]["excluded_passages"], 2)

    def test_wrong_version_missing_and_changed_source_never_claim_validation(self):
        # REQ-004: Current source bytes must match both document and passage versions.
        self.add(
            "quotes",
            "q-wrong-version",
            "Different version.",
            ("ref-file-source",),
            sha="f" * 64,
        )
        wrong = self.api.get_quote_context("q-wrong-version")
        self.assertEqual(wrong["status"], "source_unverified")
        self.assertFalse(wrong["source"]["passage_hash_matches"])
        (self.root / "paper.pdf").write_bytes(b"changed")
        changed = self.api.get_quote_context("q-selected")
        self.assertEqual(changed["source"]["file_status"], "hash_mismatch")
        self.assertEqual(changed["following"], [])
        (self.root / "paper.pdf").unlink()
        missing = self.api.get_quote_context("q-selected")
        self.assertEqual(missing["source"]["file_status"], "missing")
        self.assertFalse(missing["source"]["file_url"])

    def test_outside_root_unknown_and_empty_inputs_fail_explicitly(self):
        # REQ-004: Registered paths cannot allow source reads outside the library.
        self.add("references", "ref-file-outside", "Outside", (), path="../outside.pdf")
        self.add("quotes", "q-outside", "Outside passage.", ("ref-file-outside",))
        self.assertEqual(
            self.api.get_quote_context("q-outside")["source"]["file_status"],
            "outside_library",
        )
        with self.assertRaises(KeyError):
            self.api.get_quote_context("unknown")
        for bad in ("", "  ", None, 1, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.api.get_quote_context(bad)
        for bad in (-1, 11, 1.5, True, None, "2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.api.get_quote_context("q-selected", bad)

    def test_unresolved_source_empty_text_and_unrecorded_hash_are_explicit(self):
        # REQ-004: Missing attribution, content or source hashes cannot imply readiness.
        self.add("quotes", "q-unresolved", "No source.", ("ref-file-unknown",))
        self.assertEqual(
            self.api.get_quote_context("q-unresolved")["status"], "source_unresolved"
        )
        self.add("quotes", "q-empty", "  ", ("ref-file-source",))
        with self.assertRaisesRegex(ValueError, "no text"):
            self.api.get_quote_context("q-empty")
        self.add("quotes", "q-nohash", "Unbound passage.", ("ref-file-source",), sha="")
        self.assertEqual(
            self.api.get_quote_context("q-nohash")["source"]["file_status"],
            "unrecorded_hash",
        )

    def test_text_is_never_shortened_and_machine_extraction_stays_unverified(self):
        # REQ-004: Large passages remain literal; matching bytes do not promote provenance.
        literal = "Long original evidence. " * 1000
        self.add(
            "quotes",
            "q-long",
            literal,
            ("ref-file-source",),
            page=3,
            verification="machine_extracted",
        )
        result = self.api.get_quote_context("q-long", 0)
        self.assertEqual(result["selected"]["text"], literal)
        self.assertFalse(result["selected"]["registry_verified"])
        self.assertFalse(result["coverage"]["text_truncated"])

    def test_cached_source_window_refreshes_with_database_and_source_changes(self):
        # REQ-004: Cached source order cannot outlive DB versions or fresh file hashes.
        first = self.api.get_quote_context("q-last", 10)
        self.assertEqual(first["following"], [])
        self.add(
            "quotes",
            "q-after",
            "A newly indexed passage.",
            ("ref-file-source",),
            page=3,
            block=1,
        )
        another = ResearchAPI(Store(self.root)).get_quote_context("q-last", 10)
        self.assertEqual([row["quote_id"] for row in another["following"]], ["q-after"])
        (self.root / "paper.pdf").write_bytes(b"new source version")
        changed = self.api.get_quote_context("q-last", 10)
        self.assertEqual(changed["status"], "source_unverified")
        self.assertFalse(changed["source"]["source_hash_matches"])

    def test_external_wal_append_invalidates_cached_window(self):
        # REQ-004: Active WAL transactions can change rows without changing main DB mtime.
        with closing(sqlite3.connect(self.root / "data/quotes.sqlite")) as writer:
            self.assertEqual(
                writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal"
            )
            writer.execute("BEGIN")
            writer.execute("SELECT count(*) FROM records").fetchone()
            self.assertEqual(self.api.get_quote_context("q-last", 10)["following"], [])
            self.add(
                "quotes",
                "q-wal",
                "A committed WAL passage.",
                ("ref-file-source",),
                page=3,
                block=1,
            )
            result = self.api.get_quote_context("q-last", 10)
            self.assertEqual(
                [row["quote_id"] for row in result["following"]], ["q-wal"]
            )
