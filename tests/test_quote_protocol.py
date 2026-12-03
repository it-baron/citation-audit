"""Quotation verification contracts exercised through HTTP and actual MCP stdio."""

import hashlib
import http.client
import json
import socket
import subprocess
import sys
import unittest
from urllib.parse import urlencode

from tests import test_viewer as fixtures


class QuoteProtocolTests(unittest.TestCase):
    setUp = fixtures.ViewerTests.setUp
    tearDown = fixtures.ViewerTests.tearDown
    add = fixtures.ViewerTests.add
    request = fixtures.ViewerTests.request

    def post_json(
        self, payload, raw=False, content_type="application/json", headers=None
    ):
        client = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=20
        )
        client.request(
            "POST",
            "/api/verify-quote",
            body=payload if raw else json.dumps(payload),
            headers={"Content-Type": content_type, **(headers or {})},
        )
        response = client.getresponse()
        status, body = response.status, response.read()
        client.close()
        return status, json.loads(body)

    def hashes(self):
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }

    def post_raw_body(self, body, length=None, half_close=False):
        client = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=10
        )
        client.putrequest("POST", "/api/verify-quote")
        client.putheader("Content-Type", "application/json")
        if length is not None:
            client.putheader("Content-Length", length)
        client.endheaders(body)
        if half_close:
            client.sock.shutdown(socket.SHUT_WR)
        response = client.getresponse()
        status, result = response.status, json.loads(response.read())
        client.close()
        return status, result

    def test_http_exact_text_provenance_and_no_registry_writes(self):
        # REQ-001: A confirmed quote preserves literal text and source/page data.
        before = self.hashes()
        literal = "exact verification <script>alert(1)</script>"
        status, result = self.post_json({"text": literal, "source": "ref-file-source"})
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "exact_match")
        self.assertEqual(result["input_text"], literal)
        match = result["matches"][0]
        self.assertEqual(match["exact_quote"], literal)
        self.assertEqual(match["quote_id"], "q-first")
        self.assertEqual(match["source_id"], "ref-file-source")
        self.assertEqual(match["pdf_page"], 2)
        self.assertIn("PDF page 2", match["locator"])
        self.assertEqual(match["citation"], "Full bibliography")
        self.assertEqual(match["pdf_url"], "/files/ref-file-source")
        self.assertTrue(match["registry_verified"])
        self.assertEqual(self.hashes(), before)

    def test_http_json_media_type_is_case_insensitive(self):
        # REQ-001: Valid HTTP media type casing cannot reject a quotation request.
        literal = "second verification paragraph"
        status, result = self.post_json(
            {"text": literal}, content_type="Application/JSON; charset=utf-8"
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "exact_match")
        self.assertEqual(result["matches"][0]["exact_quote"], literal)

    def test_http_changed_negation_offers_literal_replacement_without_exact_verdict(
        self,
    ):
        # REQ-001: Similar wording with changed meaning remains a proposed replacement.
        original = "Verification routines preserve collective judgement."
        self.add(
            "quotes",
            "q-negation",
            "Paper title",
            original,
            ("ref-file-source",),
            "paper.pdf",
            4,
            1,
        )
        changed = "Verification routines do not preserve collective judgement."
        status, result = self.post_json({"text": changed, "source": "ref-file-source"})
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "no_exact_match")
        self.assertFalse(result["matches"])
        candidates = [
            c for c in result["alternatives"] if c["quote_id"] == "q-negation"
        ]
        self.assertTrue(candidates)
        self.assertEqual(candidates[0]["exact_quote"], original)
        self.assertTrue(any(d["operation"] != "equal" for d in candidates[0]["diff"]))

    def test_http_source_scope_and_invalid_arguments(self):
        # REQ-001: Source scoping cannot accept a quote from another paper.
        self.add(
            "references",
            "ref-file-empty",
            "Empty source",
            "Empty citation",
            (),
            "paper.pdf",
        )
        status, scoped = self.post_json(
            {"text": "second verification paragraph", "source": "ref-file-empty"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(scoped["verdict"], "not_found")
        self.assertFalse(scoped["matches"])
        self.assertFalse(scoped["alternatives"])
        invalid = [
            {},
            [],
            None,
            {"text": ""},
            {"text": " \n\t "},
            {"text": "valid quotation", "extra": True},
            {"text": 42},
            {"text": None},
            {"text": True},
            {"text": "x" * 5001},
            *(
                {"text": "valid quotation", "limit": limit}
                for limit in (True, False, None, "5", 1.5, 0, -1, 11)
            ),
            *(
                {"text": "valid quotation", "source": source}
                for source in (None, True, 42, [])
            ),
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                status, result = self.post_json(payload)
                self.assertEqual(status, 400)
                self.assertIn("error", result)
        self.assertEqual(self.post_json("{invalid", raw=True)[0], 400)
        self.assertEqual(self.post_json('{"text":', raw=True)[0], 400)
        self.assertEqual(
            self.post_json({"text": "valid quotation"}, content_type="text/plain")[0],
            415,
        )
        self.assertEqual(
            self.post_json({"text": "valid quotation", "source": "does-not-exist"})[0],
            404,
        )
        self.assertEqual(
            self.post_json(
                {"text": "valid quotation"},
                headers={"Origin": "https://elsewhere.test"},
            )[0],
            403,
        )

    def test_http_formatting_only_and_boundary_values_preserve_source_bytes(self):
        # REQ-001: Formatting matches remain distinct, with unmodified replacement bytes.
        original = "Source text preserves\ncollective verification."
        self.add(
            "quotes",
            "q-lines",
            "Paper title",
            original,
            ("ref-file-source",),
            "paper.pdf",
            5,
            1,
        )
        status, result = self.post_json(
            {
                "text": "Source text preserves collective verification.",
                "source": "ref-file-source",
                "limit": 1,
            },
            content_type="application/json; charset=utf-8",
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "formatting_match")
        self.assertEqual(result["matches"][0]["exact_quote"], original)
        self.assertEqual(self.post_json({"text": "z" * 5000, "limit": 10})[0], 200)

    def test_http_duplicate_text_reports_source_selection_ambiguity(self):
        # REQ-001: Matching wording in multiple sources does not choose an attribution.
        original = "The same literal quotation appears in both source documents."
        self.add(
            "references",
            "ref-file-copy",
            "Second source",
            "Second citation",
            (),
            "paper.pdf",
        )
        self.add(
            "quotes",
            "q-copy-one",
            "First title",
            original,
            ("ref-file-source",),
            "paper.pdf",
            6,
            1,
        )
        self.add(
            "quotes",
            "q-copy-two",
            "Second title",
            original,
            ("ref-file-copy",),
            "paper.pdf",
            6,
            1,
        )
        status, result = self.post_json({"text": original})
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "exact_match")
        self.assertGreaterEqual(result["match_count"], 2)
        self.assertTrue(result["source_selection_required"])
        self.assertEqual(
            {q["source_id"] for q in result["matches"]},
            {"ref-file-source", "ref-file-copy"},
        )
        _, selected = self.post_json({"text": original, "source": "ref-file-copy"})
        self.assertFalse(selected["source_selection_required"])
        self.assertEqual(
            [q["source_id"] for q in selected["matches"]], ["ref-file-copy"]
        )

    def test_uploaded_text_matches_without_becoming_verified_transcription(self):
        # REQ-001: Real uploaded passages retain machine-extraction provenance.
        before = self.hashes()
        literal = "A newly uploaded paper describes verification responsibilities."
        boundary = "quote-verification-upload"
        body = (
            "--"
            + boundary
            + '\r\nContent-Disposition: form-data; name="file"; filename="paper.txt"'
            + "\r\nContent-Type: text/plain\r\n\r\n"
            + literal
            + "\r\n--"
            + boundary
            + "--\r\n"
        ).encode()
        client = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=30
        )
        client.request(
            "POST",
            "/api/documents",
            body=body,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
        response = client.getresponse()
        status, uploaded = response.status, json.loads(response.read())
        client.close()
        self.assertEqual(status, 201)
        status, result = self.post_json(
            {"text": literal, "source": uploaded["document_id"]}
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["verdict"], "exact_match")
        match = result["matches"][0]
        self.assertEqual(match["exact_quote"], literal)
        self.assertEqual(match["verification"], "machine_extracted")
        self.assertFalse(match["registry_verified"])
        self.assertEqual(self.hashes(), before)

    def test_html_native_and_htmx_escape_input_and_literal_result(self):
        # REQ-001: Verification remains usable without JS and never injects source markup.
        literal = "exact verification <script>alert(1)</script>"
        path = "/verify-quote?" + urlencode(
            {"text": literal, "source": "ref-file-source"}
        )
        for headers in ({}, {"HX-Request": "true"}):
            with self.subTest(headers=headers):
                status, _, raw = self.request(path, headers)
                html = raw.decode()
                self.assertEqual(status, 200)
                self.assertIn("&lt;script&gt;", html)
                self.assertNotIn("<script>alert(1)</script>", html)
                self.assertIn("/quotes/q-first", html)
                self.assertIn("Verify quote", html)

    def test_openapi_declares_verification_input_and_result(self):
        # REQ-001: The published HTTP contract exposes the new agent operation.
        status, _, body = self.request("/openapi.json")
        self.assertEqual(status, 200)
        spec = json.loads(body)
        operation = spec["paths"]["/api/verify-quote"]["post"]
        self.assertEqual(operation["operationId"], "verifyQuote")
        self.assertIn("application/json", operation["requestBody"]["content"])
        self.assertIn("200", operation["responses"])
        self.assertIn("400", operation["responses"])

    def test_native_form_without_query_and_invalid_limit(self):
        # REQ-001: The initial form is available and malformed form inputs fail clearly.
        status, _, raw = self.request("/verify-quote")
        self.assertEqual(status, 200)
        self.assertIn('name="text"', raw.decode())
        self.assertEqual(
            self.request("/verify-quote?text=valid+quotation&limit=0")[0], 400
        )
        self.assertEqual(self.request("/verify-quote?text=")[0], 400)

    def test_http_body_framing_and_encoding_fail_explicitly(self):
        # REQ-001: Invalid body framing never hangs or reaches quote comparison.
        for length, expected in (
            (None, 400),
            ("0", 400),
            ("invalid", 400),
            ("65537", 413),
        ):
            with self.subTest(length=length):
                status, result = self.post_raw_body(b"", length)
                self.assertEqual(status, expected)
                self.assertIn("error", result)
        status, result = self.post_raw_body(b'{"text":', "100", half_close=True)
        self.assertEqual(status, 400)
        self.assertIn("Incomplete", result["error"])
        self.assertEqual(self.post_raw_body(b"\xff", "1")[0], 400)

    def test_http_corrupt_corpus_returns_explicit_error(self):
        # REQ-001: A real unreadable SQLite corpus cannot produce a positive verdict.
        (self.data / "quotes.sqlite").write_bytes(b"not a SQLite database")
        status, result = self.post_json({"text": "second verification paragraph"})
        self.assertEqual(status, 500)
        self.assertIn("error", result)
        self.assertNotIn("verdict", result)
        status, _, body = self.request(
            "/verify-quote?text=second+verification+paragraph"
        )
        self.assertEqual(status, 500)
        self.assertIn("Unable to read", body.decode())

    def test_real_stdio_quote_verdict_annotations_and_errors(self):
        # REQ-001: An agent receives exact source text through the actual MCP transport.
        before = self.hashes()
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "quote-contract-test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "verify_quote",
                    "arguments": {
                        "text": "second verification paragraph",
                        "source": "ref-file-source",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "verify_quote",
                    "arguments": {"text": "valid quotation", "extra": 1},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "verify_quote", "arguments": {"text": ""}},
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "index_document",
                    "arguments": {"path": str(self.root / "missing-paper.txt")},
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
            timeout=30,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        tool = next(
            t for t in replies[1]["result"]["tools"] if t["name"] == "verify_quote"
        )
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertTrue(tool["annotations"]["idempotentHint"])
        self.assertFalse(tool["annotations"]["destructiveHint"])
        self.assertEqual(tool["inputSchema"]["required"], ["text"])
        self.assertFalse(replies[2]["result"]["isError"])
        result = replies[2]["result"]["structuredContent"]
        self.assertEqual(result["verdict"], "exact_match")
        self.assertEqual(
            result["matches"][0]["exact_quote"], "second verification paragraph"
        )
        self.assertEqual(replies[3]["error"]["code"], -32602)
        self.assertTrue(replies[4]["result"]["isError"])
        self.assertTrue(replies[5]["result"]["isError"])
        self.assertIn(
            "existing regular file", replies[5]["result"]["content"][0]["text"]
        )
        self.assertEqual(self.hashes(), before)

    def test_real_stdio_invalid_type_size_scope_and_limit_matrix(self):
        # REQ-001: MCP rejects malformed inputs before comparisons or source access.
        arguments = [
            {},
            {"text": 42},
            {"text": None},
            {"text": True},
            {"text": "x" * 5001},
            {"text": "quotation text", "unexpected": True},
            *(
                {"text": "quotation text", "limit": v}
                for v in (0, -1, 11, True, "5", 1.5)
            ),
            *({"text": "quotation text", "source": v} for v in (True, 42, None)),
        ]
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "quote-boundary-test", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            *(
                {
                    "jsonrpc": "2.0",
                    "id": i + 2,
                    "method": "tools/call",
                    "params": {"name": "verify_quote", "arguments": values},
                }
                for i, values in enumerate(arguments)
            ),
            {
                "jsonrpc": "2.0",
                "id": 100,
                "method": "tools/call",
                "params": {
                    "name": "verify_quote",
                    "arguments": {"text": "quotation text", "source": "missing-source"},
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
            timeout=30,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        replies = [json.loads(line) for line in process.stdout.splitlines()]
        for reply, values in zip(replies[1:-1], arguments, strict=True):
            with self.subTest(arguments=values):
                self.assertEqual(reply["error"]["code"], -32602)
        self.assertTrue(replies[-1]["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
