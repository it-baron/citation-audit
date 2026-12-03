"""REQ-004: Contextual evidence through real HTTP and MCP transport."""

import http.client
import json
import subprocess
import sys
import threading
import unittest
import zipfile

from citation_audit.app import ViewerServer
from citation_audit.store import Store
from tests import test_quote_context as fixtures


class ContextProtocolTests(unittest.TestCase):
    setUp = fixtures.QuoteContextTests.setUp
    tearDown = fixtures.QuoteContextTests.tearDown
    add = fixtures.QuoteContextTests.add

    def test_http_context_parameters_source_binding_and_openapi(self):
        # REQ-004: HTTP rejects source overrides and returns the same literal context.
        server = ViewerServer(("127.0.0.1", 0), Store(self.root))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:

            def get(path):
                client = http.client.HTTPConnection(
                    "127.0.0.1", server.server_port, timeout=10
                )
                try:
                    client.request("GET", path)
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    client.close()

            status, body = get("/api/quotes/q-selected/context?surrounding=1")
            self.assertEqual(status, 200)
            self.assertEqual(body["selected"]["text"], "Exact selected passage.")
            self.assertEqual([p["quote_id"] for p in body["following"]], ["q-next"])
            for params in (
                "surrounding=-1",
                "surrounding=11",
                "surrounding=",
                "surrounding=1.5",
                "surrounding=1&surrounding=2",
                "source=ref-file-other",
            ):
                self.assertEqual(
                    get("/api/quotes/q-selected/context?" + params)[0], 400
                )
            self.assertEqual(get("/api/quotes/unknown/context")[0], 404)
            status, spec = get("/openapi.json")
            self.assertEqual(status, 200)
            operation = spec["paths"]["/api/quotes/{id}/context"]["get"]
            self.assertEqual(operation["operationId"], "getQuoteContext")
            self.assertEqual(operation["parameters"][1]["schema"]["minimum"], 0)
            self.assertEqual(operation["parameters"][1]["schema"]["maximum"], 10)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)

    def test_real_mcp_context_and_legacy_audit_honor_policy_registry_directory(self):
        # REQ-004: MCP --policy uses the selected local registry for all reader tools.
        (self.root / "data").rename(self.root / "custom-records")
        policy = self.root / "policy.json"
        policy.write_text(
            json.dumps({"schema_version": 1, "registry_data": "custom-records"})
        )
        xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        for text in (
            "Claim [1, PDF p. 1].",
            "References",
            "[1] A. Example (2026). Synthetic paper. https://doi.org/10.1234/example",
        ):
            xml += "<w:p><w:r><w:t>" + text + "</w:t></w:r></w:p>"
        xml += "</w:body></w:document>"
        with zipfile.ZipFile(self.root / "sample.docx", "w") as archive:
            archive.writestr("word/document.xml", xml)
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "context-test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "get_quote_context",
                    "arguments": {"quote_id": "q-selected", "surrounding": 1},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_quote_context",
                    "arguments": {"quote_id": "q-selected", "source": "ref-file-other"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "audit_references",
                    "arguments": {"document_path": "sample.docx"},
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
                "--policy",
                str(policy),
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
        tool = next(
            row
            for row in replies[2]["result"]["tools"]
            if row["name"] == "get_quote_context"
        )
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertFalse(tool["annotations"]["openWorldHint"])
        self.assertEqual(
            tool["inputSchema"]["properties"]["surrounding"]["maximum"], 10
        )
        result = replies[3]["result"]["structuredContent"]
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["source"]["actual_sha256"], self.sha)
        self.assertEqual(replies[4]["error"]["code"], -32602)
        self.assertEqual(
            replies[5]["result"]["structuredContent"]["references_registered"], 1
        )
        self.assertFalse((self.root / "data").exists())
