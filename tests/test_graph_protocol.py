"""REQ-005: Declared evidence graphs through bounded HTTP and MCP adapters."""

import http.client
import json
import subprocess
import sys
import threading
import unittest

from citation_audit.app import ViewerServer
from citation_audit.store import Store
from tests import test_quote_context as fixtures


class GraphProtocolTests(unittest.TestCase):
    setUp = fixtures.QuoteContextTests.setUp
    tearDown = fixtures.QuoteContextTests.tearDown
    add = fixtures.QuoteContextTests.add

    def graph(self):
        return {
            "schema_version": 1,
            "problems": [
                {"id": "problem-one", "question": "What does the source report?"}
            ],
            "contexts": [
                {
                    "id": "context-one",
                    "domain": "Synthetic study",
                    "actors": ["Example participants"],
                    "task": "Read evidence",
                    "unit": "Passage",
                    "constraints": [],
                }
            ],
            "claims": [
                {
                    "id": "claim-one",
                    "text": "Exact selected passage.",
                    "problem_id": "problem-one",
                    "context_ids": ["context-one"],
                }
            ],
            "relations": [
                {
                    "id": "relation-one",
                    "type": "supports",
                    "from": {"kind": "quote", "id": "q-selected"},
                    "to": {"kind": "claim", "id": "claim-one"},
                    "rationale": "A declared synthetic relation, requiring review.",
                    "status": "proposed",
                    "evidence": [
                        {
                            "claim_id": "claim-one",
                            "context_id": "context-one",
                            "quote_id": "q-selected",
                            "source_id": "ref-file-source",
                            "pdf_page": 1,
                            "sha256": self.sha,
                            "text": "Exact selected passage.",
                        }
                    ],
                }
            ],
        }

    def test_real_http_filters_and_path_boundary_preserve_review_status(self):
        # REQ-005: Graph search is bounded to declared library JSON and stays nonsemantic.
        (self.root / "graph.json").write_text(json.dumps(self.graph()))
        (self.root / "escape.json").symlink_to(self.root.parent / "outside.json")
        server = ViewerServer(("127.0.0.1", 0), Store(self.root))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:

            def get(query):
                client = http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=10
                )
                try:
                    client.request("GET", "/api/evidence-graph?" + query)
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    client.close()

            status, body = get(
                "graph_path=graph.json&problem=problem-one&context=context-one&query=selected&limit=1"
            )
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "valid")
            self.assertEqual(
                body["validation"]["semantic_support"], "not_assessed_by_validator"
            )
            self.assertEqual(body["validation"]["proposed_relations"], 1)
            self.assertEqual(len(body["claims"]), 1)
            for params in (
                "graph_path=../outside.json",
                "graph_path=escape.json",
                "graph_path=paper.pdf",
                "graph_path=graph.json&limit=0",
                "graph_path=graph.json&limit=101",
                "graph_path=graph.json&source=other",
                "graph_path=graph.json&limit=1&limit=2",
            ):
                self.assertEqual(get(params)[0], 400)
            self.assertEqual(get("graph_path=missing.json")[0], 404)
            broken = self.graph()
            broken["claims"][0]["problem_id"] = "missing"
            (self.root / "broken.json").write_text(json.dumps(broken))
            status, body = get("graph_path=broken.json")
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "invalid")
            self.assertEqual(body["claims"], [])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

    def test_real_mcp_search_graph_validates_bounds_and_keeps_structural_status(self):
        # REQ-005: Agents get graph provenance and declared status, never inferred support.
        (self.root / "graph.json").write_text(json.dumps(self.graph()))
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "graph-test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "search_evidence_graph",
                    "arguments": {
                        "graph_path": "graph.json",
                        "problem": "problem-one",
                        "limit": 1,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "search_evidence_graph",
                    "arguments": {"graph_path": "graph.json", "limit": 101},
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
            input="".join(json.dumps(message) + "\n" for message in messages),
            text=True,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = {
            row["id"]: row for row in map(json.loads, process.stdout.splitlines())
        }
        self.assertEqual(len(replies[2]["result"]["tools"]), 10)
        tool = next(
            row
            for row in replies[2]["result"]["tools"]
            if row["name"] == "search_evidence_graph"
        )
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertFalse(tool["annotations"]["openWorldHint"])
        self.assertEqual(replies[3]["result"]["structuredContent"]["status"], "valid")
        self.assertEqual(replies[4]["error"]["code"], -32602)
