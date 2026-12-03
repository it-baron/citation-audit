"""REQ-002: Declarative audit covers every paragraph and rejects false matches."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from xml.sax.saxutils import escape

from citation_audit.document_audit import audit_document
from citation_audit.document_reader import read_document
from citation_audit.ingestion import index_bytes
from citation_audit.library import initialize_library
from citation_audit.policy import parse_policy, read_policy
from citation_audit.quote_matching import closest_passage
from citation_audit.reference_audit import audit_references
from citation_audit.report import render_report
from citation_audit.store import Store

TEXT = "People share checking know-how to support collective work."
TITLE = "A synthetic study of shared checks"
DOI = "https://doi.org/10.1234/synthetic-audit"
REF = '[1] Example Researcher. "' + TITLE + '." 2026. ' + DOI
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def p(text: str) -> str:
    return "<w:p><w:r><w:t>" + escape(text) + "</w:t></w:r></w:p>"


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        initialize_library(self.root)
        self.store = Store(self.root)
        self.add_source("alpha", TEXT, DOI)

    def tearDown(self):
        self.temporary.cleanup()

    def add_source(
        self, key: str, text: str, url: str, citation_suffix: str = ""
    ) -> None:
        source = self.root / (key + ".txt")
        source.write_text(text)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        reference = {
            "id": "ref-file-" + key,
            "title": TITLE,
            "text": TITLE,
            "status": "verified",
            "sources": [],
            "attributes": {
                "repository_path": source.name,
                "sha256": sha,
                "canonical_url": url,
                "full_citation": REF.replace(DOI, url) + citation_suffix,
                "date": "2026",
                "authors": ["Example Researcher"],
            },
        }
        quote = {
            "id": "quote-" + key,
            "title": TITLE,
            "text": text,
            "sources": [reference["id"]],
            "status": "verified",
            "locator": "PDF p. 1",
            "attributes": {
                "repository_path": source.name,
                "sha256": sha,
                "pdf_page": 1,
                "verification": "verified_transcription",
            },
        }
        for kind, record in (("references", reference), ("quotes", quote)):
            with (
                closing(sqlite3.connect(self.root / "data" / (kind + ".sqlite"))) as db,
                db,
            ):
                db.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                    (
                        record["id"],
                        record["title"],
                        record["text"],
                        "",
                        json.dumps(record),
                        "2026-01-01",
                        "",
                    ),
                )

    def doc(self, paragraphs: tuple[str, ...], extra: str = "", parts=None) -> Path:
        path = self.root / "document.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="'
                + W
                + '"><w:body>'
                + "".join(p(text) for text in paragraphs)
                + extra
                + "</w:body></w:document>",
            )
            for name, value in (parts or {}).items():
                archive.writestr(
                    name, '<w:root xmlns:w="' + W + '">' + value + "</w:root>"
                )
        return path

    def audit(self, text: str, policy=None, refs: tuple[str, ...] = (REF,)):
        path = self.doc((text, "References", *refs))
        return audit_document(path, self.store, parse_policy(policy or {}))

    def test_exact_quote_source_page_hash_and_deterministic_report(self):
        # REQ-002: Exact text, cited source and declared PDF page agree independently.
        text = '"' + TEXT + '" [1, PDF p. 1].'
        first = self.audit(text)
        second = audit_document(
            self.root / "document.docx", self.store, parse_policy({})
        )
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(first.status, "pass")
        self.assertEqual(first.counts.exact_quotes, 1)
        self.assertEqual(first.paragraphs[0].quotations[0].matches[0].pdf_page, 1)
        self.assertEqual(first.paragraphs[0].semantic_support, "not_assessed")
        self.assertEqual(
            first.coverage.paragraphs_read, first.coverage.paragraphs_reported
        )

    def test_negated_high_similarity_quote_fails_and_reports_actual_difference(self):
        # REQ-002: A high lexical score cannot approve a materially changed quote.
        report = self.audit(
            '"People do not share checking know-how to support collective work." [1, PDF p. 1].'
        )
        self.assertEqual(report.status, "fail")
        self.assertIn("direct_quote_mismatch", {i.code for i in report.issues})
        quote = report.paragraphs[0].quotations[0]
        self.assertEqual(quote.verdict, "no_exact_match")
        self.assertGreater(quote.alternatives[0].lexical_similarity, 0.8)
        self.assertTrue(
            any("not" in change.input for change in quote.alternatives[0].differences)
        )

    def test_exact_quote_on_wrong_page_fails(self):
        # REQ-002: Literal matching does not excuse a wrong declared PDF page.
        report = self.audit('"' + TEXT + '" [1, PDF p. 7].')
        self.assertEqual(report.counts.exact_quotes, 1)
        self.assertIn("pdf_page_mismatch", {i.code for i in report.issues})
        self.assertEqual(report.status, "fail")

    def test_printed_pages_require_explicit_mapping(self):
        # REQ-002: Printed-to-PDF offsets are never guessed.
        text = '"' + TEXT + '" [1, p. 42].'
        report = self.audit(text)
        self.assertEqual(report.status, "review")
        self.assertIn("locator_unchecked", {i.code for i in report.issues})
        mapped = self.audit(text, {"printed_page_maps": {"1": {"42": 1}}})
        self.assertEqual(mapped.status, "pass")
        self.assertEqual(mapped.paragraphs[0].citations[0].pdf_pages, (1,))

    def test_wrong_source_cannot_match_another_library_document(self):
        # REQ-002: Direct quotations stay scoped to the source actually cited.
        self.add_source(
            "beta",
            "A different source about unrelated observations.",
            "https://doi.org/10.1234/other",
        )
        report = self.audit(
            '"' + TEXT + '" [1, PDF p. 1].',
            {"source_overrides": {"1": "ref-file-beta"}},
        )
        self.assertEqual(report.status, "fail")
        self.assertIn("direct_quote_mismatch", {i.code for i in report.issues})
        self.assertFalse(report.paragraphs[0].quotations[0].matches)

    def test_undefined_duplicate_missing_sources_and_malformed_citations_fail(self):
        # REQ-002: Bibliographic incompleteness cannot be reported as pass.
        report = self.audit("A claim [8, PDF p. 1] and [1-0].", refs=(REF, REF))
        codes = {i.code for i in report.issues}
        self.assertTrue(
            {"undefined_reference", "duplicate_reference", "unparsed_citation"} <= codes
        )
        self.assertEqual(report.status, "fail")
        empty = self.audit("A claim [1].", refs=("[1] Unregistered source. 2025.",))
        self.assertIn("missing_source", {i.code for i in empty.issues})

    def test_all_body_table_nested_textbox_and_auxiliary_paragraphs_appear_once(self):
        # REQ-002: Tables/text boxes/notes/headers are not silently omitted or duplicated.
        table = "<w:tbl><w:tr><w:tc>" + p("Table cell") + "</w:tc></w:tr></w:tbl>"
        box = (
            "<w:p><w:r><w:t>Outer</w:t><w:drawing><w:txbxContent>"
            + p("Inner")
            + "</w:txbxContent></w:drawing></w:r></w:p>"
        )
        path = self.doc(
            ("", "Claim [1, PDF p. 1].", "References", REF),
            table + box,
            {"word/header1.xml": p("Header"), "word/footnotes.xml": p("Footnote")},
        )
        document = read_document(path)
        texts = tuple(item.text for item in document.paragraphs)
        self.assertEqual(texts.count("Inner"), 1)
        self.assertIn("Outer", texts)
        self.assertNotIn("OuterInner", texts)
        self.assertTrue({"Table cell", "Header", "Footnote", ""} <= set(texts))
        report = audit_document(path, self.store, parse_policy({}))
        self.assertEqual(len(report.paragraphs), len(texts))
        self.assertTrue(report.coverage.unsupported)

    def test_formatting_match_policy_is_explicit(self):
        # REQ-002: Layout normalization remains separate from literal matching.
        self.add_source(
            "wrapped",
            TEXT.replace("share ", "share\n"),
            "https://doi.org/10.1234/wrapped",
        )
        policy = {"source_overrides": {"1": "ref-file-wrapped"}}
        text = '"' + TEXT + '" [1, PDF p. 1].'
        report = self.audit(text, policy)
        self.assertEqual(report.paragraphs[0].quotations[0].verdict, "formatting_match")
        strict = self.audit(text, {**policy, "allow_formatting_matches": False})
        self.assertEqual(strict.status, "fail")
        self.assertIn("direct_quote_mismatch", {i.code for i in strict.issues})

    def test_policy_expectation_must_exist_in_document(self):
        # REQ-002: An external good quote cannot stand in for absent document text.
        report = self.audit(
            "A short paraphrase [1, PDF p. 1].",
            {
                "expectations": [
                    {"paragraph": 1, "text": TEXT, "reference": 1},
                    {"paragraph": 999, "text": TEXT, "reference": 1},
                ]
            },
        )
        self.assertEqual(sum(i.code == "expectation_missing" for i in report.issues), 2)
        self.assertEqual(report.status, "fail")

    def test_source_bytes_changed_and_ambiguous_versions_fail(self):
        # REQ-002: Hash/version mismatches are independent from lexical evidence.
        (self.root / "alpha.txt").write_text("Changed original bytes")
        report = self.audit('"' + TEXT + '" [1, PDF p. 1].')
        self.assertIn("source_hash_mismatch", {i.code for i in report.issues})
        self.add_source("version-two", TEXT + " More.", DOI)
        ambiguous = self.audit("A claim [1, PDF p. 1].")
        self.assertIn("ambiguous_source", {i.code for i in ambiguous.issues})

    def test_uncited_and_long_paragraphs_remain_reported(self):
        # REQ-002: Long text is split into queries without truncating document text.
        text = ("People share checking know-how. " * 180).strip()
        report = self.audit(text)
        self.assertEqual(report.paragraphs[0].text, text)
        self.assertEqual(report.paragraphs[0].query_chunks, 2)
        self.assertEqual(report.status, "review")
        self.assertEqual(report.paragraphs[0].semantic_support, "not_assessed")

    def test_html_escapes_document_source_and_disallows_script_urls(self):
        # REQ-002: Reports display untrusted text without executing it.
        report = self.audit('<script>alert("unsafe")</script> [1, PDF p. 1].')
        html = render_report(report)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn('scope="col"', html)
        self.assertIn('scope="row"', html)
        self.assertIn('tabindex="0"', html)
        self.assertIn("Semantic support: not assessed", html)

    def test_invalid_policy_schema_paths_rules_types_and_input_fail(self):
        # REQ-002: Invalid declarations fail at the input boundary, not as empty success.
        cases = (
            {"schema_version": True},
            {"top_matches": True},
            {"registry_data": "../secret"},
            {"registry_data": "/tmp/library"},
            {"registry_data": "data/../secret"},
            {"unknown": 1},
            {"rules": {"invented": "error"}},
            {"rules": {"missing_source": "pass"}},
            {"citation_style": "apa"},
            {"source_overrides": {"01": "source"}},
            {"expectations": [{"text": ""}]},
        )
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_policy(value)
        path = self.root / "policy.json"
        path.write_text('{"registry_data":"custom/data"}')
        self.assertEqual(read_policy(path).registry_data, "custom/data")
        textfile = self.root / "invalid.txt"
        textfile.write_text("Not a DOCX")
        with self.assertRaises(ValueError):
            read_document(textfile)

    def test_conflicting_doi_never_falls_back_to_matching_title_year(self):
        # REQ-002: A known contradictory identifier defeats title similarity.
        reference = REF.replace("10.1234/synthetic-audit", "10.1234/contradictory")
        report = self.audit("A claim [1, PDF p. 1].", refs=(reference,))
        self.assertEqual(report.references[0].source_ids, ())
        self.assertIn("missing_source", {i.code for i in report.issues})

    def test_malformed_docx_errors_are_input_errors(self):
        # REQ-002: Corrupt archives and XML report clean input errors.
        path = self.root / "broken.docx"
        path.write_bytes(b"Not a ZIP archive")
        with self.assertRaises(ValueError):
            read_document(path)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", "<not-closed>")
        with self.assertRaises(ValueError):
            read_document(path)

    def test_expectations_cannot_hide_in_skipped_paragraph_kinds(self):
        # REQ-002: Explicit checks against excluded paragraph roles must be rejected.
        report = self.audit(
            "A claim [1, PDF p. 1].",
            {"expectations": [{"paragraph": 2, "text": "References", "reference": 1}]},
        )
        self.assertEqual(report.status, "fail")
        self.assertIn("expectation_missing", {i.code for i in report.issues})

    def test_long_unbroken_text_is_not_sent_as_oversize_query(self):
        # REQ-002: Query splitting handles content without whitespace.
        text = "x" * 6000
        report = self.audit(text)
        self.assertEqual(report.paragraphs[0].query_chunks, 2)
        self.assertEqual(report.paragraphs[0].text, text)

    def test_truncated_quote_hits_do_not_produce_false_page_error(self):
        # REQ-002: A limit on displayed hits does not prove a page is absent.
        with closing(sqlite3.connect(self.root / "data/quotes.sqlite")) as db, db:
            original = json.loads(
                db.execute("SELECT payload FROM records LIMIT 1").fetchone()[0]
            )
            for page in (2, 3, 4):
                original["id"] = "quote-page-" + str(page)
                original["attributes"]["pdf_page"] = page
                original["locator"] = "PDF p. " + str(page)
                db.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                    (
                        original["id"],
                        TITLE,
                        TEXT,
                        "",
                        json.dumps(original),
                        "2026-01-01",
                        "",
                    ),
                )
        report = self.audit('"' + TEXT + '" [1, PDF p. 4].')
        self.assertNotIn("pdf_page_mismatch", {i.code for i in report.issues})
        self.assertEqual(report.status, "review")
        self.assertTrue(report.paragraphs[0].quotations[0].matches_truncated)

    def test_legacy_mcp_audit_resolves_new_uploads_without_claiming_visual_verification(
        self,
    ):
        # REQ-002: init/import/MCP-reference-audit resolves the same local library.
        imported = index_bytes(
            self.store,
            "uploaded.txt",
            b"Unique uploaded source text.",
            title="A new synthetic uploaded research paper",
            year="2026",
            doi="10.1234/portable-import",
        )
        path = self.doc(
            (
                "Claim [1, p. 1].",
                "References",
                "[1] A new synthetic uploaded research paper. 2026. https://doi.org/10.1234/portable-import",
            )
        )
        report = audit_references(self.root, path.name)
        self.assertEqual(report["references_registered"], 1)
        self.assertEqual(report["references_with_hash_verified_text"], 1)
        self.assertEqual(
            report["references"][0]["reference_registry_ids"],
            (imported["document_id"],),
        )

    def test_legacy_mcp_audit_rejects_conflicting_identifiers(self):
        # REQ-002: Older MCP response contract obeys the same identity invariant.
        path = self.doc(
            (
                "Claim [1, p. 1].",
                "References",
                REF.replace(DOI, "https://doi.org/10.1234/wrong"),
            )
        )
        report = audit_references(self.root, path.name)
        self.assertEqual(report["references_registered"], 0)

    def test_pdf_page_zero_is_invalid(self):
        # REQ-002: Missing-page sentinel zero is not a physical PDF page.
        report = self.audit('"' + TEXT + '" [1, PDF p. 0].')
        self.assertEqual(report.status, "fail")
        self.assertIn("unparsed_citation", {i.code for i in report.issues})

    def test_explicit_source_with_missing_doi_is_not_a_conflicting_doi(self):
        # REQ-002: A publisher URL is not a contradictory DOI.
        self.add_source("publisher", TEXT, "https://example.org/paper")
        report = self.audit(
            '"' + TEXT + '" [1, PDF p. 1].',
            {"source_overrides": {"1": "ref-file-publisher"}},
        )
        self.assertNotIn("source_identity_mismatch", {i.code for i in report.issues})

    def test_paragraph_candidate_retrieval_reports_its_bounded_scope(self):
        # REQ-002: Paragraph ranking has a declared budget, not an exhaustive claim.
        with closing(sqlite3.connect(self.root / "data/quotes.sqlite")) as db, db:
            original = json.loads(
                db.execute("SELECT payload FROM records LIMIT 1").fetchone()[0]
            )
            for number in range(30):
                original["id"] = "quote-extra-" + str(number)
                db.execute(
                    "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                    (
                        original["id"],
                        TITLE,
                        TEXT,
                        "",
                        json.dumps(original),
                        "2026-01-01",
                        "",
                    ),
                )
        report = self.audit("People share checking know-how [1, PDF p. 1].")
        paragraph = report.paragraphs[0]
        self.assertEqual(paragraph.candidate_scope, "cited_sources")
        self.assertEqual(paragraph.candidate_budget, 12)
        self.assertEqual(paragraph.candidates_examined, 12)
        self.assertTrue(paragraph.candidates)

    def test_low_similarity_paragraph_candidates_remain_visible_without_quote_approval(
        self,
    ):
        # REQ-002: Prose scores below the quotation-suggestion floor remain inspectable.
        query = "People investigate thermal propulsion and analyze geological mineral deposits through satellite measurements."
        self.assertIsNone(closest_passage(TEXT, query))
        report = self.audit(query + " [1, PDF p. 1].")
        candidate = report.paragraphs[0].candidates[0]
        self.assertGreater(candidate.lexical_similarity, 0)
        self.assertLess(candidate.lexical_similarity, 0.45)
        self.assertEqual(candidate.verdict, "lexical_candidate")
        self.assertTrue(candidate.differences)
        self.assertEqual(report.paragraphs[0].semantic_support, "not_assessed")
        quoted = self.audit('"' + query + '" [1, PDF p. 1].')
        self.assertEqual(quoted.status, "fail")
        self.assertFalse(quoted.paragraphs[0].quotations[0].matches)
        self.assertFalse(quoted.paragraphs[0].quotations[0].alternatives)

    def test_shared_url_cannot_override_a_conflicting_doi_in_either_auditor(self):
        # REQ-002: A shared publisher URL cannot validate a contradictory DOI.
        shared_url = " https://example.invalid/paper"
        self.add_source("shared-url", TEXT, DOI, shared_url)
        reference = (
            REF.replace(DOI, "https://doi.org/10.1234/contradictory") + shared_url
        )
        report = self.audit('"' + TEXT + '" [1, PDF p. 1].', refs=(reference,))
        self.assertEqual(report.references[0].source_ids, ())
        self.assertEqual(report.status, "fail")
        legacy = audit_references(self.root, "document.docx")
        self.assertEqual(legacy["references_registered"], 0)
        self.assertEqual(legacy["references_with_hash_verified_text"], 0)


if __name__ == "__main__":
    unittest.main()
