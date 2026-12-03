"""REQ-005: Graph validation preserves provenance and recorded assessments."""

import argparse
import copy
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from citation_audit.evidence_graph import query_graph, validate_graph
from citation_audit.graph_cli import add_graph_commands, run_graph
from citation_audit.graph_models import parse_graph, read_graph
from citation_audit.graph_search import search_graph
from citation_audit.ingestion import index_bytes
from citation_audit.library import initialize_library
from citation_audit.store import Store


class EvidenceGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = tempfile.TemporaryDirectory()
        cls.template = Path(cls.fixture.name) / "library"
        initialize_library(cls.template)
        store = Store(cls.template)
        evidence = []
        for number, text in enumerate(
            (
                "The synthetic team records its review reasons.",
                "The synthetic group records its acceptance reasons.",
            ),
            1,
        ):
            imported = index_bytes(
                store,
                f"source-{number}.txt",
                text.encode(),
                title=f"Synthetic example {number}",
            )
            quote = store.search("", imported["document_id"], size=1).records[0]
            evidence.append(
                {
                    "claim_id": f"claim-{number}",
                    "context_id": f"context-{number}",
                    "quote_id": quote.id,
                    "source_id": imported["document_id"],
                    "pdf_page": None,
                    "sha256": quote.sha256,
                    "text": quote.text,
                    "locator": quote.locator,
                }
            )
        cls.seed = {
            "schema_version": 1,
            "problems": [
                {
                    "id": "problem-shared",
                    "question": "How are acceptance decisions made inspectable?",
                }
            ],
            "contexts": [
                {
                    "id": "context-1",
                    "domain": "engineering",
                    "actors": ["reviewers"],
                    "task": "accepting a simulated output",
                    "unit": "team",
                    "constraints": ["synthetic records"],
                },
                {
                    "id": "context-2",
                    "domain": "operations",
                    "actors": ["operators"],
                    "task": "closing a simulated case",
                    "unit": "group",
                    "constraints": ["synthetic records"],
                },
            ],
            "claims": [
                {
                    "id": f"claim-{i}",
                    "text": evidence[i - 1]["text"],
                    "problem_id": "problem-shared",
                    "context_ids": [f"context-{i}"],
                    "mechanism": "recording acceptance rationale",
                    "tags": ["traceability", "collective work"],
                }
                for i in (1, 2)
            ],
            "relations": [
                {
                    "id": f"support-{i}",
                    "type": "supports",
                    "from": {"kind": "quote", "id": evidence[i - 1]["quote_id"]},
                    "to": {"kind": "claim", "id": f"claim-{i}"},
                    "rationale": "The synthetic sentence states the specified recording action.",
                    "evidence": [evidence[i - 1]],
                    "status": "proposed",
                }
                for i in (1, 2)
            ]
            + [
                {
                    "id": "analogy-1",
                    "type": "analogous_to",
                    "from": {"kind": "claim", "id": "claim-1"},
                    "to": {"kind": "claim", "id": "claim-2"},
                    "rationale": "A shared declared mechanism may be compared across the different contexts.",
                    "evidence": evidence,
                    "status": "proposed",
                }
            ],
        }

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "library"
        shutil.copytree(self.template, self.root)
        self.store = Store(self.root)
        self.raw = copy.deepcopy(self.seed)

    def tearDown(self):
        self.temporary.cleanup()

    def save(self, raw=None) -> Path:
        path = self.root / "graph.json"
        path.write_text(json.dumps(self.raw if raw is None else raw))
        return path

    def test_literal_provenance_validates_without_promoting_proposed_edges(self):
        # REQ-005: Provenance validity is separate from semantic or review status.
        path = self.save()
        before = path.read_bytes()
        graph = read_graph(path)
        first = validate_graph(graph, self.store)
        second = validate_graph(graph, self.store)
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(first.status, "valid")
        self.assertEqual(first.proposed_relations, 3)
        self.assertEqual(first.reviewed_relations, 0)
        self.assertEqual(first.semantic_support, "not_assessed_by_validator")
        self.assertTrue(
            all(
                check.literal_verdict == "exact_match"
                for check in first.evidence_checks
            )
        )
        self.assertTrue(
            all(not check.registry_verified for check in first.evidence_checks)
        )
        self.assertEqual(path.read_bytes(), before)
        self.assertTrue(
            all(relation.status == "proposed" for relation in graph.relations)
        )

    def test_reviewed_relation_requires_note_and_remains_a_recorded_assessment(self):
        # REQ-005: A reviewed label needs provenance of the assessment, not an auto verdict.
        self.raw["relations"][0]["status"] = "reviewed"
        invalid = validate_graph(parse_graph(self.raw), self.store)
        self.assertIn("missing_review_note", {issue.code for issue in invalid.issues})
        self.raw["relations"][0][
            "review_note"
        ] = "I checked this synthetic sentence against the declared context and kept its limited scope."
        valid = validate_graph(parse_graph(self.raw), self.store)
        self.assertEqual(valid.status, "valid")
        self.assertEqual(valid.reviewed_relations, 1)
        self.assertEqual(valid.semantic_support, "not_assessed_by_validator")

    def test_ids_claim_context_links_and_relation_endpoints_are_checked(self):
        # REQ-005: Missing or ambiguous graph identities never silently resolve.
        changes = (
            (lambda raw: raw["claims"][0].update(id="problem-shared"), "duplicate_id"),
            (
                lambda raw: raw["claims"][0].update(problem_id="missing"),
                "unknown_problem",
            ),
            (lambda raw: raw["claims"][0].update(context_ids=[]), "missing_context"),
            (
                lambda raw: raw["claims"][0].update(context_ids=["missing"]),
                "unknown_context",
            ),
            (
                lambda raw: raw["relations"][0]["to"].update(kind="quote"),
                "invalid_target",
            ),
            (
                lambda raw: raw["relations"][0]["from"].update(kind="claim"),
                "invalid_origin",
            ),
            (
                lambda raw: raw["relations"][0]["evidence"][0].update(
                    context_id="context-2"
                ),
                "evidence_context_mismatch",
            ),
        )
        for change, code in changes:
            with self.subTest(code=code):
                raw = copy.deepcopy(self.seed)
                change(raw)
                report = validate_graph(parse_graph(raw), self.store)
                self.assertEqual(report.status, "invalid")
                self.assertIn(code, {issue.code for issue in report.issues})

    def test_wrong_text_source_hash_page_or_locator_invalidates_evidence(self):
        # REQ-005: Contextual provenance checks each declared evidence coordinate.
        for field, value, code in (
            ("text", "A fabricated source sentence.", "literal_mismatch"),
            ("source_id", "ref-missing", "source_mismatch"),
            ("sha256", "0" * 64, "source_hash_mismatch"),
            ("pdf_page", 9, "page_mismatch"),
            ("locator", "an invented locator", "locator_mismatch"),
            ("quote_id", "quote-missing", "invalid_quote"),
        ):
            with self.subTest(field=field):
                raw = copy.deepcopy(self.seed)
                raw["relations"][0]["evidence"][0][field] = value
                report = validate_graph(parse_graph(raw), self.store)
                self.assertEqual(report.status, "invalid")
                self.assertIn(code, {issue.code for issue in report.issues})

    def test_superseded_quote_is_not_active_evidence(self):
        # REQ-005: Earlier active records cannot remain evidence after supersession.
        old = self.raw["relations"][0]["evidence"][0]["quote_id"]
        with (
            closing(sqlite3.connect(self.root / "research/uploads/index.sqlite")) as db,
            db,
        ):
            row = db.execute(
                "SELECT title,text,meta,payload,created_at FROM records WHERE id=?",
                (old,),
            ).fetchone()
            payload = json.loads(row[3])
            payload["id"] = "upload-quote-superseding"
            db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    payload["id"],
                    row[0],
                    row[1],
                    row[2],
                    json.dumps(payload),
                    row[4],
                    old,
                ),
            )
        report = validate_graph(parse_graph(self.raw), Store(self.root))
        self.assertEqual(report.status, "invalid")
        self.assertIn("invalid_quote", {issue.code for issue in report.issues})

    def test_analogy_requires_evidence_for_both_claims_but_mutual_edges_are_valid(self):
        # REQ-005: Analogy transfer has two evidence sides and is not constrained to a DAG.
        self.raw["relations"][2]["evidence"] = self.raw["relations"][2]["evidence"][:1]
        report = validate_graph(parse_graph(self.raw), self.store)
        self.assertIn(
            "analogy_evidence_missing", {issue.code for issue in report.issues}
        )
        raw = copy.deepcopy(self.seed)
        reverse = copy.deepcopy(raw["relations"][2])
        reverse["id"] = "analogy-reverse"
        reverse["from"]["id"], reverse["to"]["id"] = "claim-2", "claim-1"
        raw["relations"].append(reverse)
        self.assertEqual(validate_graph(parse_graph(raw), self.store).status, "valid")
        raw["relations"][-1]["to"]["id"] = "claim-2"
        self.assertIn(
            "self_analogy",
            {
                issue.code
                for issue in validate_graph(parse_graph(raw), self.store).issues
            },
        )

    def test_graph_search_matches_declared_context_and_reports_candidate_differences(
        self,
    ):
        # REQ-005: Metadata overlap is an inspectable suggestion, never semantic confidence.
        graph = parse_graph(self.raw)
        found = search_graph(
            graph, problem="problem-shared", context="context-2", query="operations"
        )
        self.assertEqual([claim["id"] for claim in found["claims"]], ["claim-2"])
        candidates = search_graph(graph, analogous_to="claim-1")["analogy_candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["semantic_status"], "candidate_not_assessed")
        self.assertEqual(candidates[0]["score"]["kind"], "declared_metadata_overlap")
        self.assertEqual(candidates[0]["score"]["value"], 1.0)
        self.assertTrue(candidates[0]["evidence"]["available_for_both"])
        self.assertIn(
            "domain", {item["field"] for item in candidates[0]["context_differences"]}
        )
        self.assertEqual(graph.relations[2].status, "proposed")

    def test_identical_context_values_do_not_create_cross_context_candidates(self):
        # REQ-005: Different IDs alone are not substantive context differences.
        second_id = self.raw["contexts"][1]["id"]
        self.raw["contexts"][1] = {**self.raw["contexts"][0], "id": second_id}
        result = search_graph(parse_graph(self.raw), analogous_to="claim-1")
        self.assertEqual(result["analogy_candidates"], [])

    def test_query_refuses_invalid_graph_results_and_unknown_filter_ids(self):
        # REQ-005: Invalid provenance cannot silently feed a positive search response.
        self.raw["relations"][0]["evidence"][0]["sha256"] = "0" * 64
        result = query_graph(self.save(), self.store, query="records")
        self.assertEqual(result["status"], "invalid")
        self.assertEqual(result["claims"], [])
        graph = parse_graph(self.seed)
        for filters in (
            {"problem": "absent"},
            {"context": "absent"},
            {"analogous_to": "absent"},
            {"limit": True},
        ):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                search_graph(graph, **filters)

    def test_cli_writes_new_reports_and_never_replaces_existing_history(self):
        # REQ-005: The CLI is an actual JSON pipeline with stable exit states.
        graph_path = self.save()
        parser = argparse.ArgumentParser()
        add_graph_commands(parser.add_subparsers(dest="command", required=True))
        output = self.root / "report.json"
        args = parser.parse_args(
            [
                "graph",
                "validate",
                str(graph_path),
                "--library",
                str(self.root),
                "--output",
                str(output),
            ]
        )
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(run_graph(args), 0)
            before = output.read_bytes()
            self.assertEqual(run_graph(args), 2)
        self.assertEqual(output.read_bytes(), before)
        search_output = self.root / "search.json"
        args = parser.parse_args(
            [
                "graph",
                "search",
                str(graph_path),
                "--library",
                str(self.root),
                "--output",
                str(search_output),
                "--analogous-to",
                "claim-1",
            ]
        )
        with redirect_stdout(StringIO()):
            self.assertEqual(run_graph(args), 0)
        self.assertEqual(
            json.loads(search_output.read_text())["matching_analogy_candidates"], 1
        )

    def test_schema_input_bounds_and_json_roundtrip(self):
        # REQ-005: Malformed schema data fails distinctly from invalid evidence.
        graph = parse_graph(self.seed)
        self.assertEqual(parse_graph(json.loads(json.dumps(graph.to_dict()))), graph)
        cases = []
        for field, value in (
            ("schema_version", True),
            ("schema_version", 2),
            ("unknown", 1),
        ):
            raw = copy.deepcopy(self.seed)
            raw[field] = value
            cases.append(raw)
        raw = copy.deepcopy(self.seed)
        raw["relations"][0]["evidence"][0]["pdf_page"] = 0
        cases.append(raw)
        raw = copy.deepcopy(self.seed)
        raw["claims"][0]["id"] = "unsafe/path"
        cases.append(raw)
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_graph(raw)


if __name__ == "__main__":
    unittest.main()
