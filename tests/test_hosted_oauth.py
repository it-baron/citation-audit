"""REQ-011: Real HTTP OAuth credential, challenge and tenant boundary checks."""

import base64
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiohttp import ClientSession, web

from citation_audit.hosted_auth import (
    Authorized,
    Denied,
    PlatformAuthorizer,
    parse_entitlement,
)
from citation_audit.hosted_server import create_app


class HostedOAuthTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.seen = []
        self.status = 200
        self.reason = "invalid_token"
        self.account = "account-a"
        self.administrator = False
        self.payload = None
        self.redirected = []

        async def entitlement(request):
            self.seen.append((dict(request.headers), await request.json()))
            if self.status == 302:
                raise web.HTTPFound(self.auth_url + "/sink")
            if self.status != 200:
                return web.json_response({"error": self.reason}, status=self.status)
            if self.payload is not None:
                return web.json_response(self.payload)
            grant = {
                "accountId": self.account,
                "service": "citation-audit",
                "entitlement": "unlimited",
            }
            if self.administrator:
                grant["grantType"] = "administrator"
            else:
                grant.update(
                    {
                        "subscriptionStatus": "active",
                        "validUntil": (
                            datetime.now(UTC) + timedelta(days=1)
                        ).isoformat(),
                    }
                )
            return web.json_response(grant)

        auth_app = web.Application()
        auth_app.router.add_post("/check", entitlement)

        async def sink(request):
            self.redirected.append(dict(request.headers))
            return web.json_response({})

        auth_app.router.add_route("*", "/sink", sink)
        self.auth_runner, self.auth_url = await self.start(auth_app)
        self.auth_client = ClientSession()
        self.client = ClientSession(
            headers={
                "X-Aileron-Ingress": "i" * 32,
                "X-Aileron-Client-IP": "198.51.100.10",
            }
        )
        self.runner, self.url = await self.start(
            create_app(
                Path(self.tmp.name),
                PlatformAuthorizer(
                    self.auth_url + "/check",
                    self.auth_client,
                    internal_token="s" * 32,
                    allow_loopback=True,
                ),
                ingress_secret="i" * 32,
            )
        )

    async def start(self, app):
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        return runner, f"http://127.0.0.1:{port}"

    async def asyncTearDown(self):
        await self.runner.cleanup()
        await self.auth_runner.cleanup()
        await self.client.close()
        await self.auth_client.close()
        self.tmp.cleanup()

    async def post(self, headers, name="list_documents", arguments=None):
        async with self.client.post(
            self.url + "/api/tools/" + name, headers=headers, json=arguments or {}
        ) as response:
            return response.status, await response.json(), dict(response.headers)

    def test_free_grant_requires_valid_identity_service_and_unmixed_fields(self):
        # REQ-014: Free is an explicit central grant, never an inferred payment state.
        now = datetime.now(UTC)
        grant = {
            "accountId": "free-account-a",
            "service": "citation-audit",
            "entitlement": "unlimited",
            "grantType": "free",
        }
        self.assertEqual(parse_entitlement(grant, now), Authorized("free-account-a"))
        for field, invalid in (
            ("accountId", None),
            ("accountId", 1),
            ("accountId", ""),
            ("accountId", " "),
            ("accountId", "a" * 1025),
            ("service", "cad"),
            ("service", None),
            ("entitlement", "credits"),
            ("entitlement", None),
            ("grantType", None),
            ("grantType", "Free"),
            ("grantType", "unknown"),
            ("grantType", []),
            ("grantType", {}),
            ("grantType", True),
            ("subscriptionStatus", "active"),
            ("subscriptionStatus", None),
            ("validUntil", (now + timedelta(days=1)).isoformat()),
            ("validUntil", None),
        ):
            with self.subTest(field=field, value=invalid):
                self.assertIsInstance(
                    parse_entitlement({**grant, field: invalid}, now), Denied
                )
        for missing in grant:
            with self.subTest(missing=missing):
                self.assertIsInstance(
                    parse_entitlement(
                        {k: v for k, v in grant.items() if k != missing}, now
                    ),
                    Denied,
                )
        self.assertIsInstance(
            parse_entitlement({**grant, "grantType": "administrator"}, now), Authorized
        )
        paid = {k: v for k, v in grant.items() if k != "grantType"}
        self.assertIsInstance(
            parse_entitlement(
                {
                    **paid,
                    "subscriptionStatus": "active",
                    "validUntil": (now + timedelta(days=1)).isoformat(),
                },
                now,
            ),
            Authorized,
        )

    async def test_free_http_access_keeps_credential_ip_and_tenant_boundaries(self):
        # REQ-014: Real HTTP exercises the shared gate; central provider is an edge fixture.
        self.payload = {
            "accountId": "free-account-a",
            "service": "citation-audit",
            "entitlement": "unlimited",
            "grantType": "free",
        }
        bearer = {"Authorization": "Bearer free-token"}
        key = {"X-Api-Key": "free-account-key"}
        text = b"Free accounts can inspect literal evidence."
        status, uploaded, _ = await self.post(
            bearer,
            "upload_document",
            {"filename": "free.txt", "content_base64": base64.b64encode(text).decode()},
        )
        self.assertEqual(status, 200)
        # REQ-015: Free OAuth uploads return complete results and erase the source.
        self.assertEqual(uploaded["retention"], "deleted_after_result")
        self.assertEqual(
            uploaded["result"]["contents"]["records"][0]["text"], text.decode()
        )
        document = uploaded["result"]["id"]
        self.assertEqual(
            (await self.post(key, "get_document", {"id": document}))[0], 404
        )
        for headers in (bearer, key):
            async with self.client.post(
                self.url + "/mcp",
                headers={**headers, "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            ) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(len((await response.json())["result"]["tools"]), 8)
        async with self.client.get(
            self.url + "/files/" + document, headers=bearer
        ) as response:
            self.assertEqual(response.status, 404)
        self.assertEqual(
            self.seen[-1][0]["X-Aileron-Original-Client-IP"], "198.51.100.10"
        )
        self.payload = {**self.payload, "accountId": "free-account-b"}
        self.assertEqual(
            (await self.post(key, "get_document", {"id": document}))[0], 404
        )
        async with self.client.get(
            self.url + "/files/" + document, headers=bearer
        ) as response:
            self.assertEqual(response.status, 404)
        self.status = 401
        for headers in (bearer, key):
            self.assertEqual((await self.post(headers))[0], 401)

    async def test_bearer_and_api_key_share_account_without_forwarding_other_secrets(
        self,
    ):
        # REQ-011: Only the selected credential and trusted origin reach central auth.
        token = {
            "Authorization": "Bearer opaque.token-123_~/+==",
            "X-Aileron-Original-Client-IP": "203.0.113.99",
            "X-Aileron-Service-Token": "forged",
            "X-Account-ID": "caller-selected-account",
        }
        self.assertEqual(
            (
                await self.post(
                    token, arguments={"accountId": "caller-selected-account"}
                )
            )[0],
            400,
        )
        code, uploaded, _ = await self.post(
            token,
            "upload_document",
            {
                "filename": "oauth.txt",
                "content_base64": base64.b64encode(b"OAuth tenant evidence.").decode(),
            },
        )
        self.assertEqual(code, 200)
        # REQ-015: Paid OAuth access does not bypass mandatory processing cleanup.
        self.assertEqual(uploaded["retention"], "deleted_after_result")
        self.assertEqual(
            uploaded["result"]["contents"]["records"][0]["text"],
            "OAuth tenant evidence.",
        )
        document = uploaded["result"]["id"]
        sent, body = self.seen[-1]
        self.assertEqual(body, {"service": "citation-audit"})
        self.assertEqual(sent["Authorization"], token["Authorization"])
        self.assertNotIn("X-Api-Key", sent)
        self.assertNotIn("X-Aileron-Ingress", sent)
        self.assertNotIn("X-Account-ID", sent)
        self.assertEqual(sent["X-Aileron-Service-Token"], "s" * 32)
        self.assertEqual(sent["X-Aileron-Original-Client-IP"], "198.51.100.10")
        async with self.client.get(
            self.url + "/files/" + document, headers=token
        ) as response:
            self.assertEqual(response.status, 404)
        async with self.client.post(
            self.url + "/mcp",
            headers={**token, "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("tools", (await response.json())["result"])
        self.assertEqual(
            (
                await self.post(
                    {"X-Api-Key": "key_account_a"}, "get_document", {"id": document}
                )
            )[0],
            404,
        )
        self.assertNotIn("Authorization", self.seen[-1][0])
        self.account = "account-b"
        self.administrator = True
        self.assertEqual(
            (await self.post(token, "get_document", {"id": document}))[0], 404
        )
        async with self.client.get(
            self.url + "/files/" + document, headers=token
        ) as response:
            self.assertEqual(response.status, 404)

    async def test_ambiguous_malformed_or_oversized_credentials_never_contact_platform(
        self,
    ):
        # REQ-011: No fallback from malformed/duplicate OAuth to a valid API key.
        for headers in (
            [("Authorization", "Bearer a"), ("Authorization", "Bearer b")],
            [("X-Api-Key", "valid_key"), ("Authorization", "Bearer a")],
            [("X-Api-Key", "valid_key"), ("Authorization", "")],
            [("X-Api-Key", "valid_key"), ("X-Api-Key", "valid_key")],
            {"Authorization": "Basic abc"},
            {"Authorization": "Bearer "},
            {"Authorization": "Bearer a b"},
            {"Authorization": "Bearer a,b"},
            {"Authorization": "Bearer =abc"},
            {"Authorization": "Bearer " + "a" * 2049},
        ):
            with self.subTest(headers=headers):
                code, _, response_headers = await self.post(headers)
                self.assertEqual(code, 401)
                self.assertIn(
                    'resource_metadata="https://citation-audit.aileron-tech.com/.well-known/oauth-protected-resource/mcp"',
                    response_headers["WWW-Authenticate"],
                )
        self.assertEqual(self.seen, [])
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    async def test_oauth_denials_are_rechecked_and_challenges_distinguish_scope_from_payment(
        self,
    ):
        # REQ-011: Revoked tokens never reuse a prior entitlement; scope is actionable.
        headers = {"Authorization": "Bearer opaque-token"}
        self.assertEqual((await self.post(headers))[0], 200)
        self.status = 401
        code, payload, response_headers = await self.post(headers)
        self.assertEqual((code, payload), (401, {"error": "invalid_token"}))
        self.assertIn('error="invalid_token"', response_headers["WWW-Authenticate"])
        self.status, self.reason = 403, "insufficient_scope"
        code, payload, response_headers = await self.post(headers)
        self.assertEqual((code, payload), (403, {"error": "insufficient_scope"}))
        self.assertIn(
            'error="insufficient_scope"', response_headers["WWW-Authenticate"]
        )
        self.assertIn(
            'scope="citation-audit:mcp"', response_headers["WWW-Authenticate"]
        )
        for reason in ("subscription_required", "ip_not_allowed", "unknown"):
            self.reason = reason
            code, payload, response_headers = await self.post(headers)
            self.assertEqual(code, 403)
            self.assertNotIn("WWW-Authenticate", response_headers)
            self.assertEqual(
                payload["error"], reason if reason != "unknown" else "access_denied"
            )
        self.assertEqual(len(self.seen), 6)

    async def test_oauth_provider_failure_or_mixed_grant_never_opens_library(self):
        # REQ-011: OAuth shares strict DTO parsing and does not infer a grant.
        self.status = 500
        self.assertEqual((await self.post({"Authorization": "Bearer opaque"}))[0], 503)
        self.status = 200
        self.payload = {
            "accountId": "account-a",
            "service": "citation-audit",
            "entitlement": "unlimited",
            "grantType": "administrator",
            "subscriptionStatus": "active",
        }
        self.assertEqual((await self.post({"Authorization": "Bearer opaque"}))[0], 503)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    async def test_bearer_header_limits_and_provider_redirect_confinement(self):
        # REQ-011: Standard scheme casing works; credentials never follow redirects.
        header = {"Authorization": "bEaReR  " + "a" * 2048}
        self.assertEqual((await self.post(header))[0], 200)
        self.assertEqual(self.seen[-1][0]["Authorization"], "Bearer " + "a" * 2048)
        self.status = 302
        self.assertEqual((await self.post(header))[0], 503)
        self.assertEqual(self.redirected, [])

    async def test_oauth_still_requires_trusted_ingress_and_openapi_declares_alternatives(
        self,
    ):
        # REQ-011: OAuth cannot bypass the trusted origin boundary.
        async with ClientSession() as direct:
            async with direct.post(
                self.url + "/api/tools/list_documents",
                headers={"Authorization": "Bearer opaque"},
                json={},
            ) as response:
                self.assertEqual(response.status, 403)
        self.assertEqual(self.seen, [])
        async with self.client.get(self.url + "/openapi.json") as response:
            schema = await response.json()
            self.assertEqual(schema["security"], [{"ApiKey": []}, {"OAuthBearer": []}])
            self.assertEqual(
                schema["components"]["securitySchemes"]["OAuthBearer"],
                {"type": "http", "scheme": "bearer"},
            )
