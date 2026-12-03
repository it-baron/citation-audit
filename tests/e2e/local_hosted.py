"""REQ-012: Real Citation HTTP/worker path with an explicit entitlement fixture."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, web

from citation_audit.hosted_auth import PlatformAuthorizer
from citation_audit.hosted_server import create_app

from .harness import Checks, require
from .hosted_flows import Client, Credential, hosted_flow


@asynccontextmanager
async def serve(app: web.Application) -> AsyncIterator[str]:
    runner = web.AppRunner(app, shutdown_timeout=2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    address = runner.addresses[0]
    try:
        yield "http://127.0.0.1:" + str(address[1])
    finally:
        await asyncio.wait_for(runner.cleanup(), 5)
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", address[1]), 1
            )
        except (ConnectionRefusedError, OSError):
            pass
        else:
            writer.close()
            await writer.wait_closed()
            raise AssertionError("Owned HTTP listener survived cleanup")


async def run_local(work: Path, checks: Checks, manifest: dict[str, object]) -> None:
    ingress, service_token = "synthetic-ingress-" * 3, "synthetic-service-" * 3
    primary = Credential("Authorization", "Bearer synthetic-primary")
    secondary = Credential("Authorization", "Bearer synthetic-secondary")
    admitted = asyncio.Event()

    async def entitlement(request: web.Request) -> web.Response:
        require(
            request.headers.get("X-Aileron-Service-Token") == service_token,
            "Service token not confined correctly",
        )
        require(
            request.headers.get("X-Aileron-Ingress") is None,
            "Ingress credential leaked to provider",
        )
        require(
            request.headers.get("X-Aileron-Original-Client-IP") == "198.51.100.10",
            "Original IP not preserved",
        )
        require(
            await request.json() == {"service": "citation-audit"},
            "Caller controls entitlement service",
        )
        accounts = {
            primary.value: "synthetic-primary",
            secondary.value: "synthetic-secondary",
        }
        account = accounts.get(request.headers.get("Authorization", ""))
        if account is None:
            return web.json_response({"error": "invalid_token"}, status=401)
        admitted.set()
        return web.json_response(
            {
                "accountId": account,
                "service": "citation-audit",
                "entitlement": "unlimited",
                "grantType": "administrator",
            }
        )

    provider = web.Application()
    provider.router.add_post("/check", entitlement)
    async with (
        serve(provider) as endpoint,
        ClientSession(timeout=ClientTimeout(total=5)) as provider_client,
    ):
        auth = PlatformAuthorizer(
            endpoint + "/check",
            provider_client,
            internal_token=service_token,
            allow_loopback=True,
        )
        async with serve(
            create_app(work / "accounts", auth, ingress_secret=ingress)
        ) as base:
            client = Client(base, primary, ingress=ingress)
            try:
                await hosted_flow(client, secondary, checks, manifest)
                await body_admission(client, admitted, checks)
            finally:
                await client.close()


async def body_admission(
    client: Client, admitted: asyncio.Event, checks: Checks
) -> None:
    # REQ-009/REQ-012: A partial body cannot retain the slot after its client disconnects.
    port = urlsplit(client.base).port
    admitted.clear()
    first_reader, first = await asyncio.open_connection("127.0.0.1", port)
    second_reader, second = await asyncio.open_connection("127.0.0.1", port)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    headers = (
        f"POST /mcp HTTP/1.1\r\nHost: localhost\r\nAuthorization: {client.credential.value}\r\n"
        f"X-Aileron-Ingress: {client.ingress}\r\nX-Aileron-Client-IP: 198.51.100.10\r\n"
        f"Content-Type: application/json\r\nAccept: application/json, text/event-stream\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode()
    try:
        first.write(headers + body[:1])
        await first.drain()
        await asyncio.wait_for(admitted.wait(), 2)
        second.write(headers + body[:1])
        await second.drain()
        require(
            b"503" in await asyncio.wait_for(second_reader.readline(), 2),
            "Second partial request not rejected before buffering",
        )
        first.close()
        await first.wait_closed()
        # A bounded readiness wait, not an unbounded retry of a library mutation.
        for _ in range(20):
            response = await client.rpc("tools/list")
            if response.status == 200:
                break
            require(response.status == 503, "Unexpected post-abort status")
            await asyncio.sleep(0.1)
        require(response.status == 200, "Aborted body retained admission slot")
        checks.passed(
            "hosted-body-admission",
            "Second partial body503 before buffering; aborted first request releases slot for next200",
        )
    finally:
        first.close()
        second.close()
        await first.wait_closed()
        await second.wait_closed()
