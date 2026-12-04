"""Tenant-scoped tools: no local configuration or server-path operations."""

import base64
import binascii
import io
import shutil
import uuid
import zipfile
from pathlib import Path

from citation_audit.hosted_library import account_library
from citation_audit.hosted_process import ProcessLimits
from citation_audit.ingestion import index_bytes
from citation_audit.mcp_server import TOOLS as LOCAL_TOOLS
from citation_audit.mcp_server import Server, tool, validate_arguments

MAX_UPLOAD = 10 * 1024 * 1024
SAFE_NAMES = frozenset(
    (
        "search_quotes",
        "list_documents",
        "get_document",
        "get_quote",
        "get_quote_context",
        "verify_quote",
        "get_bibliography",
    )
)
OPERATION_SCHEMA = {
    "type": "object",
    "description": "Optional research operation on this upload before deletion; defaults to get_document. Resend the file for every operation.",
    "required": ["name", "arguments"],
    "additionalProperties": False,
    "properties": {
        "name": {
            "type": "string",
            "enum": sorted(SAFE_NAMES),
            "description": "Existing research operation to run on the uploaded file.",
        },
        "arguments": {
            "type": "object",
            "description": "Arguments for the named operation. Omit document/source IDs. For get_quote or get_quote_context use quote_text and optional pdf_page; literal text must identify one passage.",
        },
    },
}
TOOLS = tuple(t for t in LOCAL_TOOLS if t["name"] in SAFE_NAMES) + (
    tool(
        "upload_document",
        "Process authorized PDF, DOCX, TXT or Markdown bytes, maximum 10 MiB. Optional operation runs any listed research tool, such as verify_quote or get_quote_context, on this file before deletion; default is get_document. Every invocation has fresh IDs. All uploaded bytes and indexes are deleted before its result; resend the file for another operation. Quote operations use unique literal quote_text with optional pdf_page instead of previous IDs. Machine extraction is not verified transcription or scientific support.",
        {
            "operation": OPERATION_SCHEMA,
            "filename": {
                "type": "string",
                "minLength": 1,
                "maxLength": 200,
                "description": "Basename only, including .pdf, .docx, .txt or .md.",
            },
            "content_base64": {
                "type": "string",
                "minLength": 1,
                "maxLength": 4 * ((MAX_UPLOAD + 2) // 3),
                "description": "Standard base64 of original file bytes.",
            },
            "title": {
                "type": "string",
                "maxLength": 2000,
                "description": "Optional publication title supplied with the file; leave empty if unknown.",
            },
            "authors": {
                "type": "string",
                "maxLength": 2000,
                "description": "Optional bibliographic author names supplied with this publication.",
            },
            "year": {
                "type": "string",
                "maxLength": 2000,
                "description": "Optional publication year as supplied; leave empty if unknown.",
            },
            "doi": {
                "type": "string",
                "maxLength": 2000,
                "description": "Optional publication DOI as supplied; leave empty if unknown.",
            },
        },
        ("filename", "content_base64"),
        write=True,
    ),
)


def check_arguments(name: object, arguments: object) -> dict[str, object]:
    definition = next((t for t in TOOLS if t["name"] == name), None)
    if definition is None:
        raise ValueError("Unknown tool")
    checked = validate_arguments(definition["inputSchema"], arguments)
    if name == "upload_document" and "operation" in checked:
        operation = validate_arguments(OPERATION_SCHEMA, checked["operation"])
        if not isinstance(operation["arguments"], dict):
            raise ValueError("Operation arguments must be an object")
    for key, value in checked.items():
        minimum = definition["inputSchema"]["properties"][key].get("minLength", 0)
        if isinstance(value, str) and len(value) < minimum:
            raise ValueError("Empty required argument")
    return checked


def string_argument(arguments: dict[str, object], name: str) -> str:
    value = arguments[name]
    if not isinstance(value, str):
        raise ValueError("Expected a string argument")
    return value


def validate_archive(filename: str, data: bytes) -> None:
    if Path(filename).suffix.lower() != ".docx":
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > 4096
                or sum(e.file_size for e in entries) > 64 * 1024 * 1024
                or any(
                    e.file_size > 32 * 1024 * 1024 or e.flag_bits & 1 for e in entries
                )
            ):
                raise ValueError("DOCX expanded size limit exceeded")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid DOCX archive") from exc


def execute(
    storage: Path, account: str, name: str, arguments: dict[str, object]
) -> dict[str, object]:
    checked = check_arguments(name, arguments)
    if name == "upload_document":
        if "operation" in checked:
            raise ValueError("Research operations require the atomic hosted adapter")
        filename = string_argument(checked, "filename")
        if (
            filename in (".", "..")
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
        ):
            raise ValueError("A filename without a directory is required")
        try:
            data = base64.b64decode(
                string_argument(checked, "content_base64"), validate=True
            )
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid base64 document") from exc
        if not 0 < len(data) <= MAX_UPLOAD:
            raise ValueError("Document must contain 1 byte to 10 MiB")
        validate_archive(filename, data)
        available_root = storage if storage.exists() else storage.parent
        if shutil.disk_usage(available_root).free < (1024 + 128) * 1024 * 1024:
            raise ValueError("Insufficient disk reserve for an upload")
        return index_bytes(
            account_library(storage, account),
            filename,
            data,
            limits=ProcessLimits(seconds=180),
            upload_id=uuid.uuid4().hex,
            **{
                k: string_argument(checked, k)
                for k in checked
                if k not in ("filename", "content_base64")
            },
        )
    store = account_library(storage, account)
    # Explicit root prevents the local server from consulting personal settings.
    server = Server(store.root)
    return server.call(name, checked)


def source_file(storage: Path, account: str, document_id: str) -> Path:
    store = account_library(storage, account)
    path = store.source_file(document_id)
    if path is None:
        raise KeyError("Unknown document")
    return path
