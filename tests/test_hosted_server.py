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
        self.administrator = False
        self.denial = "subscription_required"
        self.seen = []
        self.seen_ips = []

        async def entitlement(request):
            self.assertEqual(request.headers.get("X-Aileron-Service-Token"), "s" * 32)
            self.assertIsNone(request.headers.get("X-Aileron-Ingress"))
            self.seen_ips.append(request.headers.get("X-Aileron-Original-Client-IP"))
            self.seen.append((request.headers.get("X-Api-Key"), await request.json()))
            if self.status != 200:
                return web.json_response({"error": self.denial}, status=self.status)
            key = request.headers.get("X-Api-Key")
            if key not in ("dwg_account_a", "dwg_account_b"):
                return web.json_response({"error": "invalid_api_key"}, status=401)
            if self.administrator:
                return web.json_response(
                    {
                        "accountId": key,
                        "service": "citation-audit",
                        "entitlement": "unlimited",
                        "grantType": "administrator",
                    }
                )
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
        self.client = ClientSession(
            headers={
                "X-Aileron-Ingress": "i" * 32,
                "X-Aileron-Client-IP": "198.51.100.10",
            }
        )
        self.auth_client = ClientSession()
        auth = PlatformAuthorizer(
            self.auth_url + "/check",
            self.auth_client,
            internal_token="s" * 32,
            allow_loopback=True,
        )
        self.runner, self.url = await self.start(
            create_app(
                Path(self.tmp.name),
                auth,
                ingress_secret="i" * 32,
            )
        )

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
        await self.auth_client.close()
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
        # REQ-015: Each response is complete; no upload ID survives processing.
        payload = result["result"]["structuredContent"]
        self.assertEqual(payload["retention"], "deleted_after_result")
        doc = payload["result"]["id"]
        quote = payload["result"]["contents"]["records"][0]["id"]
        self.assertEqual(
            payload["result"]["contents"]["records"][0]["text"], text.decode()
        )
        for name, args in [
            ("get_document", {"id": doc}),
            ("get_quote", {"id": quote}),
            ("get_quote_context", {"quote_id": quote}),
        ]:
            _, result = await self.call(name, args, "dwg_account_b")
            self.assertTrue(result["result"]["isError"])
        for key, expected in [("dwg_account_a", 404), ("dwg_account_b", 404)]:
            async with self.client.get(
                self.url + "/files/" + doc, headers={"X-Api-Key": key}
            ) as response:
                self.assertEqual(response.status, expected)
        self.assertTrue(
            all(body == {"service": "citation-audit"} for _, body in self.seen)
        )

    async def test_administrator_grant_preserves_tenant_isolation_and_revocation(self):
        # REQ-010: Administrator access bypasses billing only, never account ownership.
        self.administrator = True
        _, uploaded = await self.call(
            "upload_document",
            {
                "filename": "admin.txt",
                "content_base64": base64.b64encode(b"Admin tenant source.").decode(),
            },
        )
        # REQ-015: Administrator uploads use the same mandatory erasure lifecycle.
        self.assertEqual(
            uploaded["result"]["structuredContent"]["retention"], "deleted_after_result"
        )
        document = uploaded["result"]["structuredContent"]["result"]["id"]
        _, other = await self.call("get_document", {"id": document}, "dwg_account_b")
        self.assertTrue(other["result"]["isError"])
        self.status = 401
        self.assertEqual((await self.call("list_documents"))[0], 401)

    async def test_ingress_authentication_and_original_ip_forwarding(self):
        # REQ-010: Forged origin context never reaches the provider; IP denial stays explicit.
        async with ClientSession() as direct:
            for headers, expected in [
                (
                    {
                        "X-Api-Key": "dwg_account_a",
                        "X-Aileron-Client-IP": "198.51.100.10",
                    },
                    403,
                ),
                ({"X-Api-Key": "dwg_account_a", "X-Aileron-Ingress": "i" * 32}, 400),
                (
                    {
                        "X-Api-Key": "dwg_account_a",
                        "X-Aileron-Ingress": "wrong",
                        "X-Aileron-Client-IP": "198.51.100.10",
                    },
                    403,
                ),
            ]:
                async with direct.post(
                    self.url + "/api/tools/list_documents", headers=headers, json={}
                ) as response:
                    self.assertEqual(response.status, expected)
        self.assertEqual(self.seen, [])
        for value in (
            "198.51.100.10, 203.0.113.1",
            "127.0.0.1:8000",
            "fe80::1%eth0",
            "not-an-ip",
        ):
            async with self.client.post(
                self.url + "/api/tools/list_documents",
                headers={"X-Api-Key": "dwg_account_a", "X-Aileron-Client-IP": value},
                json={},
            ) as response:
                self.assertEqual(response.status, 400)
        async with self.client.post(
            self.url + "/api/tools/list_documents",
            headers=[
                ("X-Api-Key", "dwg_account_a"),
                ("X-Aileron-Client-IP", "198.51.100.10"),
                ("X-Aileron-Client-IP", "203.0.113.1"),
            ],
            json={},
        ) as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(self.seen, [])
        async with self.client.post(
            self.url + "/api/tools/list_documents",
            headers={
                "X-Api-Key": "dwg_account_a",
                "X-Aileron-Client-IP": "::ffff:198.51.100.10",
                "X-Aileron-Original-Client-IP": "203.0.113.1",
            },
            json={},
        ) as response:
            self.assertEqual(response.status, 200)
        self.assertEqual(self.seen_ips, ["198.51.100.10"])
        self.status, self.denial = 403, "ip_not_allowed"
        code, result = await self.call("list_documents")
        self.assertEqual((code, result), (403, {"error": "ip_not_allowed"}))

    def test_entitlement_variants_reject_mixed_unknown_and_expired_grants(self):
        # REQ-010: Administrator and paid variants cannot be mixed or inferred.
        from citation_audit.hosted_auth import Authorized, Denied, parse_entitlement

        now = datetime.now(UTC)
        common = {
            "accountId": "account-a",
            "service": "citation-audit",
            "entitlement": "unlimited",
        }
        admin = {**common, "grantType": "administrator"}
        self.assertIsInstance(parse_entitlement(admin, now), Authorized)
        for fields in (
            {"grantType": "administrator", "subscriptionStatus": "active"},
            {"grantType": "administrator", "validUntil": None},
            {
                "grantType": "unknown",
                "subscriptionStatus": "active",
                "validUntil": (now + timedelta(days=1)).isoformat(),
            },
            {"grantType": None},
            {"grantType": "administrator", "accountId": ""},
            {"grantType": "administrator", "service": "cad"},
            {"subscriptionStatus": "active", "validUntil": now.isoformat()},
        ):
            self.assertIsInstance(parse_entitlement({**common, **fields}, now), Denied)

    def test_ip_literals_are_canonical_and_reject_ambiguous_values(self):
        # REQ-010: Exact allowlists share one representation across IPv4 and IPv6.
        from citation_audit.hosted_auth import parse_client_ip

        self.assertEqual(parse_client_ip("2001:0DB8:0:0:0:0:0:1"), "2001:db8::1")
        self.assertEqual(parse_client_ip("::ffff:c633:640a"), "198.51.100.10")
        for value in (
            "",
            "198.51.100.010",
            "example.test",
            "198.51.100.10/32",
            "fe80::1%1",
            "127.0.0.1:80",
            " 127.0.0.1",
            "127.0.0.1,::1",
        ):
            self.assertIsNone(parse_client_ip(value))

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

    async def test_size_base64_fresh_upload_and_openapi(self):
        # REQ-015: Bounded uploads reject malformed bytes and always use fresh identities.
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
        first = first["result"]["structuredContent"]
        second = second["result"]["structuredContent"]
        self.assertEqual(first["retention"], "deleted_after_result")
        self.assertEqual(second["retention"], "deleted_after_result")
        self.assertNotEqual(first["result"]["id"], second["result"]["id"])
        self.assertEqual(first["result"]["sha256"], second["result"]["sha256"])
        async with self.client.get(self.url + "/openapi.json") as r:
            schema = await r.json()
            self.assertEqual(r.status, 200)
            self.assertIn("/api/tools/upload_document", schema["paths"])
            self.assertIn("/api/process", schema["paths"])
            self.assertEqual(
                schema["components"]["securitySchemes"]["ApiKey"]["name"], "X-Api-Key"
            )
        from citation_audit.hosted_server import MAX_BODY

        async with self.client.post(
            self.url + "/api/process",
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
        # REQ-015: Re-uploading the same bytes obtains fresh, complete page evidence.
        async with self.client.post(
            self.url + "/api/process",
            headers={"X-Api-Key": "dwg_account_a"},
            json={
                "upload": {
                    "filename": "source.pdf",
                    "content_base64": base64.b64encode(data).decode(),
                }
            },
        ) as page_response:
            self.assertEqual(page_response.status, 200)
            page = (await page_response.json())["result"]["contents"]["records"][0]
            self.assertEqual(page["pdf_page"], 1)
            self.assertEqual(len(page["bbox"]), 4)
        async with self.client.post(
            self.url + "/api/process",
            headers={"X-Api-Key": "dwg_account_a"},
            json={
                "upload": {
                    "filename": "source.pdf",
                    "content_base64": base64.b64encode(data).decode(),
                },
                "operation": {
                    "name": "get_quote_context",
                    "arguments": {"quote_text": text},
                },
            },
        ) as r:
            self.assertEqual(r.status, 200)
            payload = await r.json()
        # REQ-015: PDF page/bbox/hash evidence is returned before the file is erased.
        self.assertEqual(payload["retention"], "deleted_after_result")
        context = payload["result"]
        doc = context["source"]["id"]
        quote = context["selected"]
        self.assertEqual(quote["pdf_page"], 1)
        self.assertEqual(context["selected"]["text"], text)
        self.assertEqual(
            context["source"]["actual_sha256"], hashlib.sha256(data).hexdigest()
        )
        self.assertTrue(context["source"]["source_hash_matches"])
        async with self.client.get(
            self.url + "/files/" + doc,
            headers={"X-Api-Key": "dwg_account_a", "Range": "bytes=0-4"},
        ) as r:
            self.assertEqual(r.status, 404)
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
        headers = f"POST /mcp HTTP/1.1\r\nHost: localhost\r\nX-Api-Key: dwg_account_a\r\nX-Aileron-Ingress: {'i' * 32}\r\nX-Aileron-Client-IP: 198.51.100.10\r\nContent-Type: application/json\r\nAccept: application/json, text/event-stream\r\nContent-Length: {len(body)}\r\n\r\n".encode()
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
