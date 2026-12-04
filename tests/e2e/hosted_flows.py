"""REQ-012: The same bounded protocol scenarios target local or live HTTP."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout

from examples.create_demo import SOURCE_TEXT, make_pdf

from .harness import Checks, object_value, objects, require, string


@dataclass(frozen=True)
class Credential:
    header: str
    value: str


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, object]:
        text = self.body.decode("utf-8")
        if self.headers.get("Content-Type", "").startswith("text/event-stream"):
            events = [
                line[5:].strip()
                for line in text.splitlines()
                if line.startswith("data:")
            ]
            require(bool(events), "SSE ended without JSON-RPC result")
            return object_value(json.loads(events[-1]))
        return object_value(json.loads(text))


class Client:
    def __init__(self, base: str, credential: Credential, *, ingress: str = "") -> None:
        self.base, self.credential, self.ingress = base.rstrip("/"), credential, ingress
        self.rate_waits = 0
        self.session = ClientSession(
            timeout=ClientTimeout(total=45, connect=5, sock_read=30),
            auto_decompress=False,
        )
        self.tool_names: set[str] = set()

    async def close(self) -> None:
        await self.session.close()

    async def request(
        self,
        method: str,
        path: str,
        *,
        payload: object = None,
        extra: dict[str, str] | None = None,
        credential: Credential | None = None,
    ) -> Response:
        selected = credential or self.credential
        headers = {
            selected.header: selected.value,
            "Accept": "application/json, text/event-stream",
        }
        if self.ingress:
            headers.update(
                {
                    "X-Aileron-Ingress": self.ingress,
                    "X-Aileron-Client-IP": "198.51.100.10",
                }
            )
        headers.update(extra or {})
        data = None if payload is None else json.dumps(payload).encode()
        require(
            data is None or len(data) <= 1024 * 1024,
            "Synthetic request exceeds harness cap",
        )
        if data is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(2):
            async with self.session.request(
                method,
                self.base + path,
                headers=headers,
                data=data,
                allow_redirects=False,
            ) as response:
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    require(
                        len(body) <= 4 * 1024 * 1024,
                        "HTTP response exceeds acceptance cap",
                    )
                packet = Response(response.status, dict(response.headers), bytes(body))
            if packet.status != 429 or attempt:
                return packet
            delay = packet.headers.get("Retry-After", "")
            require(
                delay.isdigit() and 0 < int(delay) <= 2,
                "429 lacks a bounded Retry-After",
            )
            require(
                packet.json().get("error") in ("rate_limit_exceeded", "server_busy"),
                "Unexpected429 must not be blindly retried",
            )
            self.rate_waits += 1
            await asyncio.sleep(int(delay))
        raise AssertionError("Unreachable request state")

    async def rpc(
        self,
        method: str,
        params: dict[str, object] | None = None,
        *,
        revision: str = "2025-11-25",
    ) -> Response:
        headers = {"MCP-Protocol-Version": revision}
        selected = dict(params or {})
        if revision == "2026-07-28":
            headers["Mcp-Method"] = method
            if isinstance(selected.get("name"), str):
                headers["Mcp-Name"] = string(selected["name"])
            selected["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": revision,
                "io.modelcontextprotocol/clientInfo": {
                    "name": "citation-synthetic-e2e",
                    "version": "1",
                },
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        response = await self.request(
            "POST",
            "/mcp",
            payload={
                "jsonrpc": "2.0",
                "id": "synthetic-e2e",
                "method": method,
                "params": selected,
            },
            extra=headers,
        )
        if response.status == 200:
            envelope = response.json()
            require(
                envelope.get("jsonrpc") == "2.0"
                and envelope.get("id") == "synthetic-e2e",
                "Wrong JSON-RPC response identity",
            )
        return response

    async def call(
        self,
        name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        failed: bool = False,
    ) -> dict[str, object]:
        response = await self.rpc(
            "tools/call", {"name": name, "arguments": dict(arguments or {})}
        )
        require(response.status == 200, f"Tool {name} HTTP status {response.status}")
        envelope = response.json()
        if failed:
            require(
                "error" in envelope
                or object_value(envelope["result"]).get("isError") is True,
                f"Tool {name} unexpectedly accepted invalid input",
            )
            return envelope
        require("error" not in envelope, f"Tool {name} JSON-RPC error")
        result = object_value(envelope["result"])
        if result.get("isError") is True:
            messages = [
                str(item.get("text", ""))[:240]
                for item in objects(result.get("content", []))
            ]
            raise AssertionError(
                f"Tool {name} returned isError: " + "; ".join(messages)
            )
        self.tool_names.add(name)
        return object_value(result["structuredContent"])

    async def process(
        self,
        upload: dict[str, object],
        name: str,
        arguments: dict[str, object] | None = None,
    ) -> dict[str, object]:
        # REQ-015: Each covered operation resends the file; retained IDs are never reused.
        response = await self.request(
            "POST",
            "/api/process",
            payload={
                "upload": upload,
                "operation": {"name": name, "arguments": arguments or {}},
            },
        )
        require(response.status == 200, f"Atomic {name} HTTP status {response.status}")
        payload = response.json()
        require(
            payload.get("retention") == "deleted_after_result",
            "Missing processing-erasure receipt",
        )
        self.tool_names.add(name)
        return object_value(payload["result"])


async def hosted_flow(
    client: Client, secondary: Credential, checks: Checks, manifest: dict[str, object]
) -> None:
    # REQ-012: Revisions are negotiated honestly; unsupported modern transport is not called supported.
    initial = {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "citation-e2e", "version": "1"},
    }
    for version in ("2025-06-18", "2025-11-25"):
        response = await client.rpc(
            "initialize", {**initial, "protocolVersion": version}, revision=version
        )
        require(
            response.status == 200
            and object_value(response.json()["result"])["protocolVersion"] == version,
            "Supported protocol initialization failed",
        )
    unsupported = await client.rpc("server/discover", revision="2026-07-28")
    require(
        unsupported.status == 400, "Unsupported modern revision not rejected explicitly"
    )
    unknown = await client.rpc("server/discover")
    require(
        object_value(unknown.json()["error"])["code"] == -32601,
        "Unknown discovery method changed",
    )
    fallback = await client.rpc(
        "initialize", {**initial, "protocolVersion": "2099-01-01"}
    )
    require(
        object_value(fallback.json()["result"])["protocolVersion"] == "2025-11-25",
        "Legacy negotiation fallback failed",
    )
    checks.passed(
        "hosted-protocol",
        "Supported2025 initialization; modern2026 rejected; unknown method and fallback bounded",
    )

    listing = await client.rpc("tools/list")
    require(listing.status == 200, "Tool listing failed")
    definitions = objects(object_value(listing.json()["result"])["tools"])
    declared = {string(item["name"]) for item in definitions}
    checks.metadata["tools"] = definitions
    checks.metadata["naming_observations"] = [
        {"shorter": shorter, "longer": longer, "mode": "observe"}
        for shorter in sorted(declared)
        for longer in sorted(declared)
        if shorter != longer and longer.startswith(shorter)
    ]
    require(
        declared == set(object_value(manifest["hosted_tools"])),
        "Declared tool set differs from scenario manifest",
    )
    for definition in definitions:
        require(
            object_value(definition["inputSchema"])["additionalProperties"] is False,
            "Tool boundary is not closed",
        )
    checks.passed(
        "hosted-inventory",
        "Dynamic tools/list equals eight covered tools; schemas retained and checked",
    )

    pdf = (
        make_pdf(SOURCE_TEXT)
        + b"\n% synthetic-run-"
        + uuid.uuid4().hex.encode()
        + b"\n"
    )
    sha = hashlib.sha256(pdf).hexdigest()
    arguments = {
        "filename": "synthetic-e2e.pdf",
        "content_base64": base64.b64encode(pdf).decode(),
        "title": "Synthetic E2E source",
        "authors": "Example Researcher",
        "year": "2026",
        "doi": "10.1234/citation-audit-demo",
    }
    checks.metadata["synthetic_upload"] = {"sha256": sha, "arguments": arguments}
    # REQ-015: New hosted uploads never share persistent IDs, even for identical bytes.
    uploaded = await client.call("upload_document", arguments)
    duplicate = await client.call("upload_document", arguments)
    source = object_value(uploaded["result"])
    document = string(source["id"])
    require(
        uploaded["retention"] == duplicate["retention"] == "deleted_after_result",
        "Mandatory erasure missing",
    )
    require(
        document != object_value(duplicate["result"])["id"],
        "Repeated upload reused its ID",
    )
    require(
        uploaded["processing_id"] != duplicate["processing_id"],
        "Processing identity reused",
    )
    checks.metadata["operation_transport"] = (
        "MCP upload_document plus atomic HTTP /api/process for file-backed research operations"
    )
    checks.passed(
        "hosted-upload",
        "Identical uploads produce fresh IDs and completed erasure receipts",
    )
    listed = await client.process(arguments, "list_documents")
    require(
        any(
            item["title"] == "Synthetic E2E source"
            for item in objects(listed["documents"])
        ),
        "Current uploaded source absent",
    )
    checks.passed(
        "hosted-list", "Only the current atomic source appears in its temporary library"
    )
    source = await client.process(arguments, "get_document")
    passages = objects(object_value(source["contents"])["records"])
    require(bool(passages), "Imported PDF has no indexed passage")
    quote_id = string(passages[0]["id"])
    require(passages[0]["pdf_page"] == 1, "Physical PDF page lost")
    bbox = passages[0]["bbox"]
    require(isinstance(bbox, list) and len(bbox) == 4, "PDF bounding box missing")
    checks.passed(
        "hosted-document", "Atomic document contents retain physical page and bbox"
    )
    search = await client.process(arguments, "search_quotes", {"query": "checking"})
    require(
        any(
            item["text"] == SOURCE_TEXT and item["sha256"] == sha
            for item in objects(search["records"])
        ),
        "Current-file BM25 lost literal evidence/hash",
    )
    checks.passed(
        "hosted-search", "BM25 searches only the supplied file, preserving source SHA"
    )
    quote = await client.process(
        arguments, "get_quote", {"quote_text": SOURCE_TEXT, "pdf_page": 1}
    )
    require(
        quote["text"] == SOURCE_TEXT and quote["sha256"] == sha,
        "Literal text/hash mismatch",
    )
    checks.passed(
        "hosted-quote", "Unique literal selector retrieves the supplied source passage"
    )
    exact = await client.process(arguments, "verify_quote", {"text": SOURCE_TEXT})
    require(exact["verdict"] == "exact_match", "Literal quote did not match")
    match = objects(exact["matches"])[0]
    require(
        match["pdf_page"] == 1 and match["sha256"] == sha,
        "Literal match provenance invalid",
    )
    require(
        match["registry_verified"] is False,
        "Machine extraction promoted to reviewed transcription",
    )
    altered = await client.process(
        arguments, "verify_quote", {"text": SOURCE_TEXT.replace("make", "do not make")}
    )
    require(altered["verdict"] == "no_exact_match", "Altered negation accepted")
    require(
        bool(objects(altered["alternatives"])[0]["diff"]), "Lexical discrepancy missing"
    )
    checks.passed(
        "hosted-verification",
        "Literal vs negated mismatch, source/page/hash and lexical differences; no semantic proof",
    )
    context = await client.process(
        arguments,
        "get_quote_context",
        {"quote_text": SOURCE_TEXT, "pdf_page": 1, "surrounding": 2},
    )
    require(context["status"] == "ready", "Source context unresolved")
    require(
        object_value(context["selected"])["text"] == SOURCE_TEXT,
        "Context is not literal",
    )
    provenance = object_value(context["source"])
    require(
        provenance["actual_sha256"] == sha
        and provenance["source_hash_matches"] is True,
        "Current source bytes mismatch",
    )
    require(
        "file_url" not in provenance and "source_path" not in provenance,
        "Deleted source has a dangling access link",
    )
    require(
        object_value(context["coverage"])["full_source_coverage"] == "unknown",
        "Context window overclaims source coverage",
    )
    require(bool(context["limits"]), "Semantic limitations missing")
    checks.passed(
        "hosted-context",
        "Literal context/current SHA/page checked during processing; no retained file link",
    )
    bibliography = await client.process(arguments, "get_bibliography")
    require(
        bool(objects(bibliography["publications"])) and bool(source["citation"]),
        "Current bibliographic metadata missing",
    )
    checks.passed(
        "hosted-bibliography",
        "Bibliography describes the just-uploaded temporary source",
    )
    file = await client.request("GET", "/files/" + document)
    ranged = await client.request(
        "GET", "/files/" + document, extra={"Range": "bytes=0-4"}
    )
    require(
        file.status == ranged.status == 404,
        "Completed source remains available after mandatory deletion",
    )
    checks.passed(
        "hosted-files", "Original bytes and ranges cannot be fetched after the result"
    )
    await negative_flows(client, secondary, document, quote_id, checks)
    require(
        client.tool_names == declared,
        "Not every dynamically declared operation was covered through atomic HTTP or MCP upload",
    )
    checks.passed(
        "hosted-rate-observation",
        f"Serialized calls without fixed pacing; {client.rate_waits} explicit bounded429 Retry-After waits",
    )


async def negative_flows(
    client: Client, secondary: Credential, document: str, quote_id: str, checks: Checks
) -> None:
    invalid = await client.request(
        "POST",
        "/mcp",
        credential=Credential("Authorization", "Bearer invalid-synthetic"),
        payload={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    require(invalid.status == 401, "Invalid auth not rejected")
    checks.passed(
        "hosted-auth",
        "Invalid credential denied before library access; live mode uses supplied OAuth",
    )
    for name, args in (
        ("get_document", {"id": "missing-synthetic"}),
        ("get_quote", {"id": "missing-synthetic"}),
        ("get_quote_context", {"quote_id": "missing-synthetic"}),
        ("get_document", {"id": "/etc/passwd"}),
        ("upload_document", {"filename": "../private.pdf", "content_base64": "eA=="}),
        ("upload_document", {"filename": "invalid.pdf", "content_base64": "!bad!"}),
        ("get_quote_context", {"quote_id": quote_id, "surrounding": 11}),
        ("index_document", {"path": "/etc/passwd"}),
    ):
        await client.call(name, object_value(args), failed=True)
    checks.passed(
        "hosted-inputs",
        "Unknown IDs, private/server paths, invalid base64 and argument bounds rejected",
    )
    original = client.credential
    client.credential = secondary
    try:
        # A real successful foreign import proves this account is valid, not merely unauthorized.
        foreign_text = "Synthetic tenant isolation " + uuid.uuid4().hex + "."
        foreign = await client.call(
            "upload_document",
            {
                "filename": "foreign.txt",
                "content_base64": base64.b64encode(foreign_text.encode()).decode(),
            },
        )
        foreign_result = object_value(foreign["result"])
        foreign_id = string(foreign_result["id"])
        require(
            objects(object_value(foreign_result["contents"])["records"])[0]["text"]
            == foreign_text,
            "Foreign account processing did not return its own source",
        )
        require(
            foreign["retention"] == "deleted_after_result",
            "Foreign account skipped cleanup",
        )
        await client.call("get_document", {"id": foreign_id}, failed=True)
        for name, args in (
            ("get_document", {"id": document}),
            ("get_quote", {"id": quote_id}),
            ("get_quote_context", {"quote_id": quote_id}),
        ):
            await client.call(name, args, failed=True)
        require(
            (await client.request("GET", "/files/" + document)).status == 404,
            "Foreign source bytes exposed",
        )
    finally:
        client.credential = original
    await client.call("get_document", {"id": foreign_id}, failed=True)
    checks.passed(
        "hosted-isolation",
        "Two valid accounts process their own source; completed IDs/bytes are unavailable in either direction",
    )
    await client.call("list_documents")
    checks.passed(
        "hosted-recovery",
        "Valid request succeeds after auth, argument and isolation failures",
    )


def load_credentials(path: Path) -> tuple[Credential, Credential]:
    require(
        path.is_file() and path.stat().st_mode & 0o077 == 0,
        "Credential file must exist with mode0600",
    )
    packet = object_value(json.loads(path.read_text()))
    result = []
    for name in ("primary", "secondary"):
        row = object_value(packet[name])
        header, value = string(row["header"]), string(row["value"])
        require(
            header in ("Authorization", "X-Api-Key")
            and bool(value)
            and "\n" not in value
            and "\r" not in value,
            "Invalid credential input",
        )
        result.append(Credential(header, value))
    require(
        result[0].header == "Authorization" and result[0].value.startswith("Bearer "),
        "Live mode requires actual primary OAuth credential",
    )
    require(result[0] != result[1], "Two separately authorized accounts required")
    return result[0], result[1]


def live_base(value: str) -> str:
    parsed = urlsplit(value)
    require(
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path in ("", "/"),
        "Live origin must be HTTPS without credentials/path/query",
    )
    return value.rstrip("/")
