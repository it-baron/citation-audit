"""REQ-001: Render quotation verdicts and preserve literal replacement text."""

import base64
import unittest
from html.parser import HTMLParser

from citation_audit import views
from citation_audit.store import Record


class ParsedPage(HTMLParser):
    """REQ-001: Inspect the escaped HTML boundary and native form controls."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))

    def by_id(self, identifier):
        return next(
            (tag, attrs)
            for tag, attrs in self.elements
            if attrs.get("id") == identifier
        )


def candidate(**changes):
    """REQ-001: A source passage with complete public provenance."""
    value = {
        "quote_id": "quote-1",
        "source_id": "source-1",
        "exact_quote": "Original source text.",
        "passage_text": "Original source text.",
        "citation": "Author (2026). Title.",
        "url": "https://example.test/paper",
        "locator": "PDF page 2",
        "pdf_page": 2,
        "pdf_url": "/files/source-1",
        "sha256": "a" * 64,
        "verification": "verified_transcription",
        "registry_verified": True,
        "match_kind": "exact_match",
        "similarity": 1.0,
        "diff": [],
    }
    value.update(changes)
    return value


def result(**changes):
    """REQ-001: Public result fixture, with no mutable cross-test state."""
    value = {
        "verdict": "not_found",
        "input_text": "Input text",
        "message": "No passage found.",
        "matches": [],
        "alternatives": [],
        "match_count": 0,
        "source_selection_required": False,
        "scope": "Stored text comparison only.",
    }
    value.update(changes)
    return value


def parse(html):
    """REQ-001: Parse escaped markup rather than compare complete HTML strings."""
    page = ParsedPage()
    page.feed(html)
    return page


class QuoteViewsTests(unittest.TestCase):
    # REQ-001: All difference operations preserve text and omit empty changes.
    def test_difference_operations_and_empty_changes(self):
        self.assertEqual(views.quote_changes([]), "")
        self.assertEqual(
            views.quote_changes(
                [{"operation": "equal", "input": "same", "source": "same"}]
            ),
            "",
        )
        self.assertEqual(
            views.quote_changes([{"operation": "insert", "input": "", "source": ""}]),
            "",
        )
        html = views.quote_changes(
            [
                {"operation": "equal", "input": "same", "source": "same"},
                {"operation": "replace", "input": "<wrong>", "source": "right & true"},
                {"operation": "delete", "input": "removed", "source": ""},
                {"operation": "insert", "input": "", "source": "inserted"},
            ]
        )
        self.assertIn(
            "Replace <del>&lt;wrong&gt;</del> with <ins>right &amp; true</ins>", html
        )
        self.assertIn("Remove <del>removed</del>", html)
        self.assertIn("Insert <ins>inserted</ins>", html)
        self.assertNotIn("<li>same", html)

    # REQ-001: Clipboard transport preserves every source character.
    def test_literal_copy_payload_preserves_line_endings_and_html(self):
        raw = (
            "\n\r\nLiteral <script>alert(1)</script> & \"quoted\" 'text'\rnext\n"
            + chr(0x1F680)
        )
        item = candidate(exact_quote=raw, passage_text="Context: " + raw)
        html = views.verification_candidate(item, 3, True)
        page = parse(html)
        tag, control = page.by_id("verified-text-3")
        self.assertEqual(tag, "input")
        self.assertEqual(control["type"], "hidden")
        self.assertEqual(control["data-copy-encoding"], "base64")
        self.assertEqual(base64.b64decode(control["value"]).decode("utf-8"), raw)
        _, reference = page.by_id("verified-text-3-reference")
        expected = "\n\n".join((raw, item["citation"], item["locator"], item["url"]))
        self.assertEqual(base64.b64decode(reference["value"]).decode("utf-8"), expected)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("Surrounding passage", html)
        self.assertIn("Lexical similarity: 100%", html)
        self.assertIn("text-comparison score", html)

    # REQ-001: The supplied status controls whether a transcription is trusted.
    def test_machine_and_unverified_sources_never_appear_as_verified(self):
        machine = views.verification_candidate(
            candidate(verification="machine_extracted", registry_verified=False),
            1,
            False,
        )
        self.assertIn("Machine-extracted text", machine)
        unverified = views.verification_candidate(
            candidate(verification="registry_record", registry_verified=False), 1, False
        )
        self.assertIn("Transcription has not been verified", unverified)
        trusted_legacy = views.verification_candidate(
            candidate(verification="registry_record", registry_verified=True), 1, False
        )
        self.assertNotIn("extraction-notice", trusted_legacy)

    # REQ-001: Exact/formatting/unknown candidate labels stay distinct from suggestions.
    def test_match_labels_and_context_visibility(self):
        for kind, label in (
            ("exact_match", "Exact characters"),
            ("formatting_match", "Formatting differs"),
            ("other", "Source wording"),
        ):
            with self.subTest(kind=kind):
                html = views.verification_candidate(
                    candidate(match_kind=kind), 1, False
                )
                self.assertIn(label, html)
                self.assertNotIn("Lexical similarity", html)
                self.assertNotIn("Surrounding passage", html)
        html = views.verification_candidate(
            candidate(match_kind="exact_match"), 1, True
        )
        self.assertIn("Suggested replacement", html)

    # REQ-001: Empty metadata is allowed; unsafe external links never become executable.
    def test_blank_metadata_and_unsafe_urls(self):
        for unsafe in (
            "",
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "file:///private/file",
        ):
            with self.subTest(url=unsafe):
                html = views.verification_candidate(
                    candidate(url=unsafe, citation="", locator="", pdf_page=0), 1, False
                )
                page = parse(html)
                hrefs = [attrs["href"] for tag, attrs in page.elements if tag == "a"]
                self.assertFalse(
                    any(
                        href.startswith(("javascript:", "data:", "file:"))
                        for href in hrefs
                    )
                )
                self.assertIn("/documents/source-1", hrefs)
                self.assertIn("/quotes/quote-1", hrefs)
        html = views.verification_candidate(
            candidate(
                quote_id="quote/<script>",
                source_id='source/"<>',
                url="https://example.test/?q=<tag>&a=1",
            ),
            1,
            False,
        )
        self.assertIn("quote%2F%3Cscript%3E", html)
        self.assertIn("&lt;tag&gt;&amp;a=1", html)
        self.assertNotIn("<script>", html)

    # REQ-001: Initial form works natively and labels every editable control.
    def test_initial_form_and_source_selection(self):
        documents = tuple(
            Record(
                id=ident,
                title=title,
                text="",
                citation="",
                url="",
                path="",
                sha256="",
                sources=(),
            )
            for ident, title in (
                ("first", "First <source>"),
                ("selected", "Second source"),
            )
        )
        html = views.verify_quote(
            documents,
            text="</textarea><script>alert(1)</script>",
            source="selected",
            limit=10,
        )
        page = parse(html)
        form = next(attrs for tag, attrs in page.elements if tag == "form")
        self.assertEqual(form["action"], "/verify-quote")
        self.assertEqual(form["method"], "get")
        self.assertEqual(form["hx-get"], "/verify-quote")
        _, field = page.by_id("quote-input")
        self.assertEqual(field["maxlength"], "5000")
        self.assertIn("required", field)
        labels = {attrs["for"] for tag, attrs in page.elements if tag == "label"}
        self.assertEqual(labels, {"quote-input", "source", "quote-limit"})
        options = [attrs for tag, attrs in page.elements if tag == "option"]
        self.assertEqual([o["value"] for o in options if "selected" in o], ["selected"])
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("verification-verdict", html)

    # REQ-001: Every public verdict and the no-result path use explicit wording.
    def test_all_verdicts_with_no_results(self):
        for verdict, label in (
            ("exact_match", "Exact match"),
            ("formatting_match", "Formatting differs"),
            ("no_exact_match", "No exact match"),
            ("not_found", "No matching passage found"),
        ):
            with self.subTest(verdict=verdict):
                html = views.verify_quote(
                    (), result(verdict=verdict, message="<message>", scope="<scope>")
                )
                self.assertIn(f'data-verdict="{verdict}"', html)
                self.assertIn(label, html)
                self.assertIn("&lt;message&gt;", html)
                self.assertIn("&lt;scope&gt;", html)
                self.assertNotIn("Closest source passages", html)
                self.assertNotIn("verification-candidate", html)

    # REQ-001: Matches and alternatives have unique literal-copy targets and honest ambiguity.
    def test_matches_alternatives_and_ambiguity(self):
        checked = result(
            verdict="exact_match",
            matches=[candidate(), candidate(quote_id="quote-2")],
            alternatives=[candidate(quote_id="quote-3")],
            match_count=7,
            source_selection_required=True,
        )
        html = views.verify_quote((), checked)
        page = parse(html)
        ids = [attrs["id"] for _, attrs in page.elements if "id" in attrs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("Source wording (7 matches)", html)
        self.assertIn("Closest source passages", html)
        self.assertIn("more than one source", html)
        for number in (1, 2, 3):
            page.by_id(f"verified-text-{number}")
        self.assertIn("3. Suggested replacement", html)
        self.assertIn('id="copy-status" role="status"', html)


if __name__ == "__main__":
    unittest.main()
