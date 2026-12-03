"""REQ-001: literal quotation verification against real SQLite sources."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from citation_audit.ingestion import initialize_stage, stage_path
from citation_audit.quote_matching import closest_passage, find_match, normalize_layout
from citation_audit.quote_verification import verify_quote
from citation_audit.store import Store


class QuoteVerificationTests(unittest.TestCase):
    # REQ-001: exact evidence, lexical alternatives and provenance stay distinct.
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.data.mkdir(parents=True)
        for kind in ("quotes", "references", "publications"):
            with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
                db.execute(
                    "CREATE TABLE records(id TEXT PRIMARY KEY,title TEXT,text TEXT,meta TEXT,payload TEXT,created_at TEXT,supersedes TEXT)"
                )
                db.execute(
                    "CREATE VIRTUAL TABLE records_fts USING fts5(title,text,meta,content='records',content_rowid='rowid')"
                )
        self.add("references", "ref-file-a", "Paper A", ())
        self.add("references", "ref-file-b", "Paper B", ())
        self.add(
            "quotes",
            "q-a",
            "Shared information does not guarantee shared understanding.",
            ("ref-file-a",),
        )
        self.add(
            "quotes",
            "q-layout",
            "The veri\nfication of a work-\nflow requires suf\ufb01cient evidence.",
            ("ref-file-a",),
        )
        self.add(
            "quotes",
            "q-html",
            'A source may contain <script> and "quotes".',
            ("ref-file-b",),
        )
        self.add(
            "quotes",
            "q-image",
            "The imaginary diagram confirms everything.",
            ("ref-image-a",),
        )
        self.store = Store(self.root)

    def tearDown(self):
        self.temporary.cleanup()

    def add(self, kind, identifier, text, sources, verified=True):
        attributes = {
            "full_citation": "Author (2026). Paper.",
            "canonical_url": "https://doi.org/10.1000/test",
            "pdf_page": 2,
            "sha256": "a" * 64,
            "repository_path": "paper.pdf",
            "transcription_verified": verified,
        }
        raw = {
            "id": identifier,
            "title": "Paper",
            "text": text,
            "sources": list(sources),
            "status": "verified" if verified else "reported",
            "locator": "PDF page 2; block 1",
            "attributes": attributes,
        }
        with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (identifier, "Paper", text, "", json.dumps(raw), "2026-12-03", ""),
            )
            db.execute("INSERT INTO records_fts(records_fts) VALUES('rebuild')")

    def test_exact_substring_returns_source_characters_and_provenance(self):
        text = "does not guarantee shared understanding"
        result = verify_quote(self.store, text)
        self.assertEqual(result["verdict"], "exact_match")
        match = result["matches"][0]
        self.assertEqual(match["exact_quote"], text)
        self.assertEqual(match["source_id"], "ref-file-a")
        self.assertEqual(match["pdf_page"], 2)
        self.assertTrue(match["registry_verified"])
        self.assertIn("does not", match["passage_text"])
        self.assertEqual(result["alternatives"], [])

    def test_layout_changes_preserve_original_substring(self):
        text = "fication of a workflow requires sufficient evidence."
        result = verify_quote(self.store, text, "ref-file-a")
        self.assertEqual(result["verdict"], "formatting_match")
        self.assertEqual(
            result["matches"][0]["exact_quote"],
            "fication of a work-\nflow requires suf\ufb01cient evidence.",
        )
        self.assertEqual(normalize_layout(result["matches"][0]["exact_quote"]), text)

    def test_negation_case_and_punctuation_are_never_exact(self):
        for text in (
            "Shared information does guarantee shared understanding.",
            "shared information does not guarantee shared understanding.",
            "Shared information does not guarantee shared understanding!",
        ):
            with self.subTest(text=text):
                result = verify_quote(self.store, text, "ref-file-a")
                self.assertEqual(result["verdict"], "no_exact_match")
                self.assertEqual(result["matches"], [])
                self.assertEqual(
                    result["alternatives"][0]["exact_quote"],
                    "Shared information does not guarantee shared understanding.",
                )
                self.assertTrue(result["alternatives"][0]["diff"])

    def test_typo_replacement_is_literal_source_and_filter_is_strict(self):
        result = verify_quote(
            self.store,
            "Shared information does not garantee shared understanding.",
            "ref-file-a",
        )
        self.assertEqual(result["verdict"], "no_exact_match")
        self.assertEqual(result["alternatives"][0]["quote_id"], "q-a")
        result = verify_quote(
            self.store,
            "Shared information does not guarantee shared understanding.",
            "ref-file-b",
        )
        self.assertFalse(result["matches"])
        self.assertTrue(
            all(v["source_id"] == "ref-file-b" for v in result["alternatives"])
        )

    def test_unknown_text_images_and_untrusted_transcription(self):
        self.assertEqual(
            verify_quote(self.store, "zxqvblm unknown qlrsn")["verdict"], "not_found"
        )
        self.assertNotEqual(
            verify_quote(self.store, "The imaginary diagram confirms everything.")[
                "verdict"
            ],
            "exact_match",
        )
        self.add(
            "quotes",
            "q-machine",
            "Machines extract tentative source words.",
            ("ref-file-b",),
            verified=False,
        )
        result = verify_quote(self.store, "Machines extract tentative source words.")
        self.assertEqual(result["verdict"], "exact_match")
        self.assertFalse(result["matches"][0]["registry_verified"])

    def test_verification_does_not_write_databases_or_mutate_source(self):
        before = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        result = verify_quote(self.store, 'A source may contain <script> and "quotes".')
        self.assertEqual(
            result["matches"][0]["exact_quote"],
            'A source may contain <script> and "quotes".',
        )
        verify_quote(self.store, "A source can contain <script> and quotes.")
        after = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        self.assertEqual(before, after)

    def test_validation_rejects_invalid_input_and_unknown_source(self):
        for text, source, limit in (
            ("", "", 5),
            ("  ", "", 5),
            ("a" * 5001, "", 5),
            ("quote", "", 0),
            ("quote", "", 11),
            ("quote", "", True),
        ):
            with self.subTest(text=text[:10], source=source, limit=limit):
                with self.assertRaises(ValueError):
                    verify_quote(self.store, text, source, limit)
        with self.assertRaises(KeyError):
            verify_quote(self.store, "quote", "ref-file-missing")

    def test_layout_normalization_never_changes_case_or_semantic_hyphens(self):
        self.assertEqual(normalize_layout("co-operation"), "co-operation")
        self.assertEqual(normalize_layout("co-\noperation"), "cooperation")
        self.assertEqual(normalize_layout("\ufb01nd  \n evidence"), "find evidence")
        self.assertIsNone(
            find_match("Checking is necessary.", "checking is necessary.")
        )

    def test_partial_words_and_partial_ligatures_are_not_quotations(self):
        for source, query in (
            ("knowledge", "know"),
            ("can nothing", "can not"),
            ("affinity", "finity"),
            ("\ufb03x", "fix"),
            ("of\ufb01ce", "fice"),
        ):
            with self.subTest(source=source, query=query):
                self.assertIsNone(find_match(source, query))
        match = find_match("knowledge; know", "know")
        self.assertEqual("knowledge; know"[match.start : match.end], "know")
        self.assertEqual(match.start, 11)
        match = find_match("\ufb03x; \ufb01x", "fix")
        self.assertEqual("\ufb03x; \ufb01x"[match.start : match.end], "\ufb01x")

    def test_whitespace_offsets_and_normalization_invariants(self):
        for source in (
            "  suf\ufb01cient  \n evidence  ",
            "sufficient\t\t evidence",
            "sufficient\r\n evidence ",
            "\ufb01nd evidence",
            "work-\nflow evidence",
        ):
            with self.subTest(source=source):
                normalized = normalize_layout(source)
                self.assertEqual(normalize_layout(normalized), normalized)
                match = find_match(source, normalized)
                literal = source[match.start : match.end]
                self.assertEqual(normalize_layout(literal), normalized)
                self.assertIn(literal, source)
        self.assertIsNone(find_match("anything", "  "))
        self.assertIsNone(closest_passage("words", "???"))
        self.assertIsNone(closest_passage("", "words"))
        self.assertIsNone(closest_passage("oranges and berries", "flying aircraft"))
        self.assertIsNone(
            closest_passage(
                "A", "A very long and unrelated sentence that has many other words"
            )
        )
        self.assertEqual(
            closest_passage("alpha beta", "alpha betx").kind, "closest_match"
        )
        self.assertEqual(
            closest_passage("alpha beta", "alpha betx!").kind, "closest_match"
        )

    def test_limit_counts_all_matching_records_and_reports_source_ambiguity(self):
        self.add(
            "quotes",
            "q-repeat",
            "Shared information does not guarantee shared understanding. Shared information does not guarantee shared understanding.",
            ("ref-file-b",),
        )
        result = verify_quote(
            self.store,
            "Shared information does not guarantee shared understanding.",
            limit=1,
        )
        self.assertEqual(result["match_count"], 2)
        self.assertEqual(len(result["matches"]), 1)
        self.assertTrue(result["source_selection_required"])

    def test_unicode_types_and_maximum_length(self):
        for text, source, limit in (
            (None, "", 5),
            (1, "", 5),
            ("quote", None, 5),
            ("quote", False, 5),
            ("quote", "", 1.0),
            ("quote\ud800", "", 5),
            ("quote", "ref\ud800", 5),
        ):
            with self.subTest(text=repr(text), source=repr(source), limit=limit):
                with self.assertRaises(ValueError):
                    verify_quote(self.store, text, source, limit)
        self.add("quotes", "q-long", "x" * 5000, ("ref-file-a",))
        self.assertEqual(verify_quote(self.store, "x" * 5000)["verdict"], "exact_match")
        self.assertIsNone(find_match("caf\u00e9", "cafe\u0301"))
        self.assertEqual(verify_quote(self.store, "???!!!")["verdict"], "not_found")

    def test_retracted_and_superseded_records_do_not_confirm_quotes(self):
        self.add(
            "quotes", "q-withdrawn", "This quotation was withdrawn.", ("ref-file-a",)
        )
        self.add(
            "quotes",
            "q-replacement",
            "This is the replacement quotation.",
            ("ref-file-a",),
        )
        with closing(sqlite3.connect(self.data / "quotes.sqlite")) as db, db:
            db.execute(
                "UPDATE records SET payload=json_set(payload,'$.status','retracted') WHERE id='q-withdrawn'"
            )
            db.execute("UPDATE records SET supersedes='q-a' WHERE id='q-replacement'")
        self.assertNotEqual(
            verify_quote(self.store, "This quotation was withdrawn.")["verdict"],
            "exact_match",
        )
        self.assertNotEqual(
            verify_quote(
                self.store,
                "Shared information does not guarantee shared understanding.",
            )["verdict"],
            "exact_match",
        )

    def test_staged_text_is_searchable_but_not_verified(self):
        path = stage_path(self.root)
        initialize_stage(path)
        document = {
            "id": "ref-upload-new",
            "title": "Upload",
            "text": "Uploaded citation",
            "sources": [],
            "status": "reported",
            "count": 1,
            "attributes": {"verification": "machine_extracted"},
        }
        passage = {
            "id": "upload-quote-new",
            "title": "Upload",
            "text": "Fresh machine extracted manuscript text.",
            "sources": ["ref-upload-new"],
            "status": "reported",
            "locator": "Paragraph 1",
            "attributes": {"verification": "machine_extracted"},
        }
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?)",
                (document["id"], "b" * 64, json.dumps(document), "2026-12-03"),
            )
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    passage["id"],
                    passage["title"],
                    passage["text"],
                    "",
                    json.dumps(passage),
                    "2026-12-03",
                    "",
                ),
            )
        for source in ("", "ref-upload-new"):
            result = verify_quote(self.store, passage["text"], source)
            self.assertEqual(result["verdict"], "exact_match")
            self.assertFalse(result["matches"][0]["registry_verified"])
            self.assertEqual(result["matches"][0]["citation"], "Uploaded citation")
        suggested = verify_quote(
            self.store, "Fresh machine extracted manuscript texts.", "ref-upload-new"
        )
        self.assertEqual(suggested["alternatives"][0]["source_id"], "ref-upload-new")

    def test_missing_source_metadata_stays_empty_and_disappearing_record_errors(self):
        self.add("quotes", "q-orphan", "Orphan source passage.", ())
        with closing(sqlite3.connect(self.data / "quotes.sqlite")) as db, db:
            db.execute(
                "UPDATE records SET payload=json_remove(payload,'$.attributes') WHERE id='q-orphan'"
            )
        result = verify_quote(self.store, "Orphan source passage.")
        self.assertEqual(result["matches"][0]["source_id"], "")
        self.assertEqual(result["matches"][0]["citation"], "")
        self.assertEqual(result["matches"][0]["sha256"], "")
        with patch.object(self.store, "get", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "disappeared"):
                verify_quote(self.store, "Orphan source passage.")

    def test_formatting_does_not_override_an_available_verbatim_match(self):
        self.add("quotes", "q-affix", "affix; \ufb03x", ("ref-file-a",))
        result = verify_quote(self.store, "ffix")
        self.assertEqual(result["verdict"], "formatting_match")
        self.assertEqual(result["matches"][0]["exact_quote"], "\ufb03x")
        self.add("quotes", "q-literal", "Here is ffix.", ("ref-file-b",))
        result = verify_quote(self.store, "ffix")
        self.assertEqual(result["verdict"], "exact_match")
        self.assertEqual(result["matches"][0]["quote_id"], "q-literal")

    def test_literal_substring_retains_context_that_can_change_its_meaning(self):
        self.add(
            "quotes", "q-context", "Never accept unchecked outputs.", ("ref-file-a",)
        )
        result = verify_quote(self.store, "accept unchecked outputs")
        self.assertEqual(result["verdict"], "exact_match")
        self.assertEqual(
            result["matches"][0]["exact_quote"], "accept unchecked outputs"
        )
        self.assertEqual(
            result["matches"][0]["passage_text"], "Never accept unchecked outputs."
        )
        self.assertIn("not confidence or semantic entailment", result["scope"])

    def test_new_records_invalidate_the_normalized_snapshot(self):
        text = "A novel source phrase."
        self.assertNotEqual(
            verify_quote(self.store, text)["verdict"], "formatting_match"
        )
        self.add("quotes", "q-new-record", "A novel  source phrase.", ("ref-file-a",))
        result = verify_quote(self.store, text)
        self.assertEqual(result["verdict"], "formatting_match")
        self.assertEqual(result["matches"][0]["exact_quote"], "A novel  source phrase.")

    def test_hyphenated_line_wraps_also_match_literal_whitespace_changes(self):
        for source, query in (
            ("Prior agent-\ngenerated content follows.", "agent- generated content"),
            ("Prior agent- generated content follows.", "agent-\ngenerated content"),
            ("Prior agent-\n generated content follows.", "agent-\tgenerated content"),
        ):
            with self.subTest(source=source, query=query):
                match = find_match(source, query)
                self.assertIsNotNone(match)
                self.assertEqual(match.kind, "formatting_match")
                self.assertEqual(
                    " ".join(source[match.start : match.end].split()),
                    " ".join(query.split()),
                )
        self.assertIsNone(
            find_match("agent-generated content", "agent generated content")
        )
        self.assertIsNone(find_match("work- flow", "workflow"))
        self.add(
            "quotes",
            "q-agent-wrap",
            "Checks of agent-\ngenerated content are situated.",
            ("ref-file-a",),
        )
        result = verify_quote(
            self.store, "Checks of agent- generated content are situated.", "ref-file-a"
        )
        self.assertEqual(result["verdict"], "formatting_match")
        self.assertEqual(
            result["matches"][0]["exact_quote"],
            "Checks of agent-\ngenerated content are situated.",
        )


if __name__ == "__main__":
    unittest.main()
