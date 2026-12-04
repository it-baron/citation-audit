"""Authenticated stateless Streamable HTTP MCP and OpenAPI entrypoint."""

import argparse
import asyncio
import contextlib
import hmac
import json
import logging
import os
import resource
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from aiohttp import ClientSession, web

from citation_audit.hosted_atomic import check_process, upload_request
from citation_audit.hosted_auth import (
    Denied,
    PlatformAuthorizer,
    authentication_challenge,
    parse_client_ip,
    parse_credentials,
)
from citation_audit.hosted_lifecycle import (
    process_file,
    sweep_abandoned,
    sweep_periodically,
)
from citation_audit.hosted_process import run_operation
from citation_audit.hosted_tools import (
    MAX_UPLOAD,
    TOOLS,
    check_arguments,
)
from citation_audit.mcp_server import PROTOCOL, SUPPORTED, error, result

ACCOUNT = web.RequestKey[str]("account_id")

MAX_BODY = 4 * ((MAX_UPLOAD + 2) // 3) + 16384


def openapi() -> dict[str, object]:
    paths = {}
    for definition in TOOLS:
        paths["/api/tools/" + definition["name"]] = {
            "post": {
                "operationId": definition["name"],
                "description": definition["description"],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {"schema": definition["inputSchema"]}
                    },
                },
                "responses": {
                    "200": {"description": "Tool result"},
                    "400": {"description": "Invalid arguments"},
                    "401": {"description": "Missing or invalid credential"},
                    "403": {"description": "Access or scope required"},
                    "503": {"description": "Unavailable or busy"},
                },
            }
        }
    paths["/files/{id}"] = {
        "get": {
            "operationId": "sourceFile",
            "parameters": [
                {
                    "name": "id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }
            ],
            "responses": {
                "200": {"description": "Original source bytes"},
                "206": {"description": "Source byte range"},
                "404": {"description": "Source not in this account"},
            },
        }
    }
    upload_schema = next(
        t["inputSchema"] for t in TOOLS if t["name"] == "upload_document"
    )
    upload_schema = {
        **upload_schema,
        "properties": {
            key: value
            for key, value in upload_schema["properties"].items()
            if key != "operation"
        },
    }
    paths["/api/process"] = {
        "post": {
            "operationId": "processUploadedSource",
            "description": "Upload a file and run one research operation atomically. All source bytes, temporary files and indexes are deleted before the result is returned. Default operation: get_document. Quote operations require unique literal quote_text and optional pdf_page instead of a previous ID.",
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": ["upload"],
                            "additionalProperties": False,
                            "properties": {
                                "upload": upload_schema,
                                "operation": {
                                    "type": "object",
                                    "required": ["name", "arguments"],
                                    "additionalProperties": False,
                                    "properties": {
                                        "name": {
                                            "type": "string",
                                            "enum": [
                                                t["name"]
                                                for t in TOOLS
                                                if t["name"] != "upload_document"
                                            ],
                                        },
                                        "arguments": {"type": "object"},
                                    },
                                },
                            },
                        }
                    }
                },
            },
            "responses": {
                "200": {
                    "description": "Result with fresh processing_id and retention=deleted_after_result"
                },
                "400": {
                    "description": "Invalid file, operation or non-unique selector"
                },
                "401": {"description": "Authentication required"},
                "403": {"description": "Access or scope required"},
                "503": {"description": "Busy or cleanup/storage unavailable"},
            },
        }
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Citation Audit hosted API", "version": "0.2.0"},
        "security": [{"ApiKey": []}, {"OAuthBearer": []}],
        "components": {
            "securitySchemes": {
                "ApiKey": {"type": "apiKey", "in": "header", "name": "X-Api-Key"},
                "OAuthBearer": {"type": "http", "scheme": "bearer"},
            }
        },
        "paths": paths,
    }


def create_app(
    storage: Path,
    authorizer: PlatformAuthorizer,
    *,
    ingress_secret: str,
    allowed_origins: tuple[str, ...] = (),
) -> web.Application:
    if not 32 <= len(ingress_secret) <= 512 or not all(
        33 <= ord(c) <= 126 for c in ingress_secret
    ):
        raise ValueError("A configured ingress secret is required")
    busy = asyncio.Lock()

    @web.middleware
    async def boundary(
        request: web.Request,
        handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
    ) -> web.StreamResponse:
        response: web.StreamResponse
        admitted = False
        try:
            origin = request.headers.getall("Origin", [])
            if origin and (len(origin) != 1 or origin[0] not in allowed_origins):
                response = web.json_response(
                    {"error": "origin_not_allowed"}, status=403
                )
            elif (
                request.path in ("/health", "/openapi.json") and request.method == "GET"
            ):
                response = await handler(request)
            elif busy.locked():
                response = web.json_response({"error": "server_busy"}, status=503)
                response.force_close()
            else:
                await busy.acquire()
                admitted = True
                ingress = request.headers.getall("X-Aileron-Ingress", [])
                if (
                    len(ingress) != 1
                    or not ingress[0].isascii()
                    or not hmac.compare_digest(ingress[0], ingress_secret)
                ):
                    raise web.HTTPForbidden(reason="untrusted_ingress")
                addresses = request.headers.getall("X-Aileron-Client-IP", [])
                client_ip = (
                    parse_client_ip(addresses[0]) if len(addresses) == 1 else None
                )
                if client_ip is None:
                    raise web.HTTPBadRequest(reason="invalid_client_ip")
                credential = parse_credentials(
                    tuple(request.headers.getall("X-Api-Key", [])),
                    tuple(request.headers.getall("Authorization", [])),
                )
                authorization = (
                    credential
                    if isinstance(credential, Denied)
                    else await authorizer.authorize(credential, client_ip)
                )
                if isinstance(authorization, Denied):
                    response = web.json_response(
                        {"error": authorization.error}, status=authorization.status
                    )
                    challenge = authentication_challenge(authorization)
                    if challenge:
                        response.headers["WWW-Authenticate"] = challenge
                else:
                    request[ACCOUNT] = authorization.account_id
                    response = await handler(request)
        except web.HTTPException as exc:
            response = web.json_response({"error": exc.reason}, status=exc.status)
        except TimeoutError:
            response = web.json_response({"error": "request_timeout"}, status=408)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            response = web.json_response({"error": "invalid_request"}, status=400)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            logging.error("Hosted storage failure (%s)", type(exc).__name__)
            response = web.json_response({"error": "storage_unavailable"}, status=503)
        finally:
            if admitted:
                busy.release()
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            }
        )
        return response

    async def read_json(request: web.Request) -> object:
        if (
            request.content_type != "application/json"
            or request.headers.get("Content-Encoding", "identity") != "identity"
        ):
            raise web.HTTPUnsupportedMediaType()
        async with asyncio.timeout(15):
            return await request.json()

    async def health(request: web.Request) -> web.StreamResponse:
        return web.json_response(
            {
                "status": "ok",
                "service": "citation-audit",
                "authorization": "checked_per_request",
            }
        )

    async def schema(request: web.Request) -> web.StreamResponse:
        return web.json_response(openapi())

    async def files(request: web.Request) -> web.StreamResponse:
        try:
            value = await run_operation(
                storage,
                request[ACCOUNT],
                "_source_file",
                {"id": request.match_info["id"]},
            )
            source = value.get("path")
            if not isinstance(source, str):
                raise ValueError("Invalid source file response")
            path = Path(source)
        except KeyError:
            raise web.HTTPNotFound() from None
        response = web.FileResponse(path)
        if path.suffix.lower() not in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
            response.headers["Content-Disposition"] = "attachment"
        return response

    async def api_tool(request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        arguments = check_arguments(name, await read_json(request))
        try:
            payload = (
                await process_file(storage, request[ACCOUNT], upload_request(arguments))
                if name == "upload_document"
                else await run_operation(storage, request[ACCOUNT], name, arguments)
            )
            return web.json_response(payload)
        except KeyError:
            raise web.HTTPNotFound() from None

    async def process(request: web.Request) -> web.StreamResponse:
        payload = check_process(await read_json(request))
        try:
            result = await process_file(storage, request[ACCOUNT], payload)
            return web.json_response(result)
        except KeyError:
            raise web.HTTPNotFound() from None

    async def mcp(request: web.Request) -> web.StreamResponse:
        if request.method != "POST":
            raise web.HTTPMethodNotAllowed(request.method, ["POST"])
        version = request.headers.get("MCP-Protocol-Version")
        if version and version not in SUPPORTED:
            raise web.HTTPBadRequest(reason="unsupported_protocol_version")
        accept = request.headers.get("Accept", "")
        if "application/json" not in accept or "text/event-stream" not in accept:
            raise web.HTTPNotAcceptable()
        raw = await read_json(request)
        if (
            not isinstance(raw, dict)
            or raw.get("jsonrpc") != "2.0"
            or not isinstance(raw.get("method"), str)
        ):
            return web.json_response(error(None, -32600, "Invalid Request"), status=400)
        identifier, method = raw.get("id"), raw["method"]
        if "id" not in raw:
            return web.Response(status=202)
        if isinstance(identifier, bool) or not isinstance(identifier, (int, str)):
            return web.json_response(
                error(None, -32600, "Invalid request id"), status=400
            )
        params = raw.get("params", {})
        if not isinstance(params, dict):
            return web.json_response(error(identifier, -32602, "Invalid params"))
        if method == "initialize":
            if (
                not isinstance(params.get("protocolVersion"), str)
                or not isinstance(params.get("capabilities"), dict)
                or not isinstance(params.get("clientInfo"), dict)
            ):
                return web.json_response(
                    error(identifier, -32602, "Invalid initialize params")
                )
            payload = {
                "protocolVersion": (
                    params["protocolVersion"]
                    if params["protocolVersion"] in SUPPORTED
                    else PROTOCOL
                ),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "citation-audit", "version": "0.2.0"},
                "instructions": "Call upload_document with authorized bytes and optional operation to run any research tool before automatic deletion. Resend the source for each operation; prior IDs cannot be reused. Existing standalone read tools access only preexisting account data. Machine extraction is not verified transcription or scientific support. Each request requires platform OAuth authorization or your API key.",
            }
        elif method == "ping":
            payload = {}
        elif method == "tools/list":
            if params.get("cursor"):
                return web.json_response(
                    error(identifier, -32602, "No continuation cursor")
                )
            payload = {"tools": list(TOOLS)}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str):
                return web.json_response(error(identifier, -32602, "Invalid tool name"))
            try:
                arguments = check_arguments(name, params.get("arguments", {}))
                atomic = (
                    upload_request(arguments) if name == "upload_document" else None
                )
            except ValueError:
                return web.json_response(
                    error(identifier, -32602, "Invalid tool or arguments")
                )
            try:
                content = (
                    await process_file(storage, request[ACCOUNT], atomic)
                    if atomic is not None
                    else await run_operation(storage, request[ACCOUNT], name, arguments)
                )
                payload = {
                    "content": [{"type": "text", "text": json.dumps(content)}],
                    "structuredContent": content,
                    "isError": False,
                }
            except (ValueError, KeyError) as exc:
                logging.info("Hosted tool rejected (%s)", type(exc).__name__)
                payload = {
                    "content": [
                        {
                            "type": "text",
                            "text": "Document not found or input could not be processed.",
                        }
                    ],
                    "isError": True,
                }
        else:
            return web.json_response(error(identifier, -32601, "Method not found"))
        return web.json_response(result(identifier, payload))

    app = web.Application(
        client_max_size=MAX_BODY,
        middlewares=[boundary],
        handler_args={
            "handler_cancellation": True,
            "auto_decompress": False,
            "read_bufsize": 8192,
            "lingering_time": 0,
            "keepalive_timeout": 5,
            "max_headers": 64,
            "max_line_size": 4096,
            "max_field_size": 4096,
        },
    )
    app.router.add_get("/health", health)
    app.router.add_get("/openapi.json", schema)
    app.router.add_route("*", "/mcp", mcp)
    app.router.add_get("/files/{id}", files)
    app.router.add_post("/api/tools/{name}", api_tool)
    app.router.add_post("/api/process", process)

    async def processing_lifecycle(app: web.Application) -> AsyncIterator[None]:
        await asyncio.to_thread(sweep_abandoned, storage)
        sweeper = asyncio.create_task(sweep_periodically(storage))
        try:
            yield
        finally:
            sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper
            await asyncio.to_thread(sweep_abandoned, storage)

    app.cleanup_ctx.append(processing_lifecycle)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("CITATION_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("CITATION_PORT", "49402"))
    )
    parser.add_argument(
        "--storage",
        type=Path,
        default=Path(os.environ.get("CITATION_STORAGE", "/data")),
    )
    args = parser.parse_args()
    endpoint = os.environ.get(
        "PLATFORM_ENTITLEMENT_URL",
        "https://platform.aileron-tech.com/api/entitlements/check",
    )
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))

    async def application() -> web.Application:
        client = ClientSession(trust_env=False)
        auth = PlatformAuthorizer(
            endpoint,
            client,
            internal_token=os.environ.get("PLATFORM_INTERNAL_TOKEN", ""),
        )
        app = create_app(
            args.storage,
            auth,
            ingress_secret=os.environ.get("CITATION_INGRESS_SECRET", ""),
        )

        async def cleanup(app: web.Application) -> None:
            await client.close()

        app.on_cleanup.append(cleanup)
        return app

    web.run_app(
        application(),
        host=args.host,
        port=args.port,
        access_log=None,
        shutdown_timeout=190,
        backlog=32,
    )


if __name__ == "__main__":
    main()
