"""REQ-009: real HTTP entitlement and tenant-isolation checks."""

import base64
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiohttp import ClientSession, web

from citation_audit.hosted_auth import PlatformAuthorizer
from citation_audit.hosted_server import create_app


class HostedHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.status = 200
        self.expired = False
        self.bad_payload = False
        self.seen = []

        async def entitlement(request):
            self.assertEqual(request.headers.get("X-Aileron-Service-Token"), "s" * 32)
            self.seen.append((request.headers.get("X-Api-Key"), await request.json()))
            if self.status != 200:
                return web.json_response({"error": "denied"}, status=self.status)
            key = request.headers.get("X-Api-Key")
            if key not in ("dwg_account_a", "dwg_account_b"):
                return web.json_response({"error": "invalid_api_key"}, status=401)
            return web.json_response(
                {
                    "accountId": key,
                    "service": "wrong" if self.bad_payload else "citation-audit",
                    "entitlement": "unlimited",
                    "subscriptionStatus": "active",
                    "validUntil": (
                        datetime.now(UTC) + timedelta(days=-1 if self.expired else 1)
                    ).isoformat(),
                }
            )

        auth_app = web.Application()
        auth_app.router.add_post("/check", entitlement)
        self.auth_runner, self.auth_url = await self.start(auth_app)
        self.client = ClientSession()
        auth = PlatformAuthorizer(
            self.auth_url + "/check",
            self.client,
            internal_token="s" * 32,
            allow_loopback=True,
        )
        self.runner, self.url = await self.start(create_app(Path(self.tmp.name), auth))

    async def start(self, app):
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        return runner, "http://127.0.0.1:" + str(
            site._server.sockets[0].getsockname()[1]
        )

    async def asyncTearDown(self):
        await self.runner.cleanup()
        await self.auth_runner.cleanup()
        await self.client.close()
        self.tmp.cleanup()

    async def rpc(self, method, params=None, key="dwg_account_a"):
        async with self.client.post(
            self.url + "/mcp",
            headers={"X-Api-Key": key, "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        ) as response:
            return response.status, await response.json()

    async def call(self, name, arguments=None, key="dwg_account_a"):
        return await self.rpc(
            "tools/call", {"name": name, "arguments": arguments or {}}, key
        )

    async def test_real_transport_upload_verify_context_and_account_isolation(self):
        # REQ-009: The full research flow uses the authenticated account only.
        code, result = await self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(result["result"]["protocolVersion"], "2025-11-25")
        _, listing = await self.rpc("tools/list")
        names = {t["name"] for t in listing["result"]["tools"]}
        self.assertIn("upload_document", names)
        self.assertFalse(
            names & {"index_document", "configure_library", "audit_references"}
        )
        text = b"Scientific claims require supporting evidence."
        _, result = await self.call(
            "upload_document",
            {
                "filename": "sample.txt",
                "content_base64": base64.b64encode(text).decode(),
                "title": "Synthetic source",
            },
        )
        doc = result["result"]["structuredContent"]["document_id"]
        _, result = await self.call(
            "verify_quote", {"text": text.decode(), "source": doc}
        )
        self.assertEqual(
            result["result"]["structuredContent"]["verdict"], "exact_match"
        )
        _, result = await self.call("search_quotes", {"query": "Scientific"})
        quote = result["result"]["structuredContent"]["records"][0]["id"]
        _, result = await self.call("get_quote_context", {"quote_id": quote})
        self.assertFalse(result["result"].get("isError"))
        for name, args in [
            ("get_document", {"id": doc}),
            ("get_quote", {"id": quote}),
            ("get_quote_context", {"quote_id": quote}),
        ]:
            _, result = await self.call(name, args, "dwg_account_b")
            self.assertTrue(result["result"]["isError"])
        for key, expected in [("dwg_account_a", 200), ("dwg_account_b", 404)]:
            async with self.client.get(
                self.url + "/files/" + doc, headers={"X-Api-Key": key}
            ) as response:
                self.assertEqual(response.status, expected)
                if expected == 200:
                    self.assertEqual(await response.read(), text)
        self.assertTrue(
            all(body == {"service": "citation-audit"} for _, body in self.seen)
        )

    async def test_auth_failures_are_closed_before_library_access(self):
        # REQ-009: Revocation, expiry, provider failure and malformed DTO deny access.
        for status, expected in [(401, 401), (403, 403), (500, 503)]:
            self.status = status
            code, _ = await self.call("list_documents")
            self.assertEqual(code, expected)
        self.status = 200
        self.expired = True
        self.assertEqual((await self.call("list_documents"))[0], 403)
        self.expired = False
        self.bad_payload = True
        self.assertEqual((await self.call("list_documents"))[0], 503)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    async def test_anonymous_bad_origin_duplicate_key_and_unsafe_tool_rejected(self):
        # REQ-009: Edge validation blocks browser cross-origin and path-based input.
        async with self.client.post(self.url + "/mcp", json={}) as r:
            self.assertEqual(r.status, 401)
        async with self.client.post(
            self.url + "/mcp",
            headers=[("X-Api-Key", "dwg_account_a"), ("X-Api-Key", "dwg_account_b")],
            json={},
        ) as r:
            self.assertEqual(r.status, 401)
        async with self.client.post(
            self.url + "/mcp",
            headers={"X-Api-Key": "dwg_account_a", "Origin": "https://evil.example"},
            json={},
        ) as r:
            self.assertEqual(r.status, 403)
        _, result = await self.call("index_document", {"path": "/etc/passwd"})
        self.assertIn("error", result)
        _, result = await self.call(
            "upload_document", {"filename": "../x.txt", "content_base64": "eA=="}
        )
        self.assertTrue("error" in result or result["result"]["isError"])

    async def test_revocation_network_failure_and_transport_validation(self):
        # REQ-009: An already used key is rechecked; transport errors never bypass it.
        self.assertEqual((await self.call("list_documents"))[0], 200)
        self.status = 401
        self.assertEqual((await self.call("list_documents"))[0], 401)
        self.status = 200
        async with self.client.get(
            self.url + "/mcp", headers={"X-Api-Key": "dwg_account_a"}
        ) as r:
            self.assertEqual(r.status, 405)
        async with self.client.post(
            self.url + "/mcp",
            headers={"X-Api-Key": "dwg_account_a", "MCP-Protocol-Version": "bad"},
            json={},
        ) as r:
            self.assertEqual(r.status, 400)
        async with self.client.post(
            self.url + "/mcp",
            headers={
                "X-Api-Key": "dwg_account_a",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        ) as r:
            self.assertEqual(r.status, 202)
            self.assertEqual(await r.read(), b"")
        await self.auth_runner.cleanup()
        self.assertEqual((await self.call("list_documents"))[0], 503)

    async def test_size_base64_duplicate_and_openapi(self):
        # REQ-009: Bounded upload rejects malformed bytes and never reextracts duplicates.
        for args in (
            {"filename": "a.txt", "content_base64": "not base64"},
            {"filename": "a.txt", "content_base64": ""},
            {"filename": "a.pdf", "content_base64": "eA=="},
        ):
            _, result = await self.call("upload_document", args)
            self.assertTrue("error" in result or result["result"]["isError"])
        args = {
            "filename": "a.txt",
            "content_base64": base64.b64encode(b"Original synthetic wording.").decode(),
        }
        _, first = await self.call("upload_document", args)
        _, second = await self.call("upload_document", args)
        self.assertFalse(first["result"]["structuredContent"]["duplicate"])
        self.assertTrue(second["result"]["structuredContent"]["duplicate"])
        async with self.client.get(self.url + "/openapi.json") as r:
            schema = await r.json()
            self.assertEqual(r.status, 200)
            self.assertIn("/api/tools/upload_document", schema["paths"])
            self.assertEqual(
                schema["components"]["securitySchemes"]["ApiKey"]["name"], "X-Api-Key"
            )
        from citation_audit.hosted_server import MAX_BODY

        async with self.client.post(
            self.url + "/api/tools/upload_document",
            headers={"X-Api-Key": "dwg_account_a", "Content-Type": "application/json"},
            data=b"x" * (MAX_BODY + 1),
        ) as r:
            self.assertEqual(r.status, 413)

    async def test_pdf_pages_context_source_hash_and_ranges(self):
        # REQ-009: Real PDF bytes, physical page and source hash survive the HTTP flow.
        import hashlib

        text = "Synthetic verification evidence on one page."
        stream = ("BT /F1 14 Tf 50 750 Td (" + text + ") Tj ET").encode()
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        data = b"%PDF-1.4\n"
        offsets = [0]
        for number, obj in enumerate(objects, 1):
            offsets.append(len(data))
            data += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
        xref = len(data)
        data += b"xref\n0 6\n0000000000 65535 f \n"
        data += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
        data += (
            b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
            + str(xref).encode()
            + b"\n%%EOF\n"
        )
        async with self.client.post(
            self.url + "/api/tools/upload_document",
            headers={"X-Api-Key": "dwg_account_a"},
            json={
                "filename": "source.pdf",
                "content_base64": base64.b64encode(data).decode(),
            },
        ) as r:
            self.assertEqual(r.status, 200)
            doc = (await r.json())["document_id"]
        _, response = await self.call("get_document", {"id": doc})
        quote = response["result"]["structuredContent"]["contents"]["records"][0]
        self.assertEqual(quote["pdf_page"], 1)
        self.assertEqual(len(quote["bbox"]), 4)
        _, response = await self.call("get_quote_context", {"quote_id": quote["id"]})
        context = response["result"]["structuredContent"]
        self.assertEqual(context["selected"]["text"], text)
        self.assertEqual(
            context["source"]["actual_sha256"], hashlib.sha256(data).hexdigest()
        )
        self.assertTrue(context["source"]["source_hash_matches"])
        async with self.client.get(
            self.url + "/files/" + doc,
            headers={"X-Api-Key": "dwg_account_a", "Range": "bytes=0-4"},
        ) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(await r.read(), b"%PDF-")
            self.assertEqual(r.headers["Cache-Control"], "no-store")

    async def test_admission_precedes_partial_body_read(self):
        # REQ-009: A second partial body is rejected before buffering or auth.
        import asyncio
        import json
        from urllib.parse import urlsplit

        port = urlsplit(self.url).port
        first_reader, first_writer = await asyncio.open_connection("127.0.0.1", port)
        second_reader, second_writer = await asyncio.open_connection("127.0.0.1", port)
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
        headers = f"POST /mcp HTTP/1.1\r\nHost: localhost\r\nX-Api-Key: dwg_account_a\r\nContent-Type: application/json\r\nAccept: application/json, text/event-stream\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        try:
            first_writer.write(headers + body[:1])
            await first_writer.drain()
            for _ in range(100):
                if self.seen:
                    break
                await asyncio.sleep(0.01)
            second_writer.write(headers + body[:1])
            await second_writer.drain()
            line = await asyncio.wait_for(second_reader.readline(), 1)
            self.assertIn(b"503", line)
            first_writer.write(body[1:])
            await first_writer.drain()
            self.assertIn(b"200", await asyncio.wait_for(first_reader.readline(), 2))
        finally:
            first_writer.close()
            second_writer.close()
            await first_writer.wait_closed()
            await second_writer.wait_closed()
