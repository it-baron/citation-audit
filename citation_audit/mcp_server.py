"""MCP 2025-11-25 stdio server for the local research archive."""

import argparse
import json
import logging
import sqlite3
import sys
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from citation_audit.reference_audit import audit_references

PROTOCOL = "2025-11-25"
SUPPORTED = (PROTOCOL, "2025-06-18")
ROOT = Path.cwd()
TEXT = {"type": "string"}
PAGE = {"type": "integer", "minimum": 1, "maximum": 100000, "default": 1}
PDF_PAGE = {"type": "integer", "minimum": 0, "maximum": 100000, "default": 0}


def tool(
    name: str,
    description: str,
    properties: dict,
    required: tuple[str, ...] = (),
    write: bool = False,
) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": not write,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    }


TOOLS = (
    tool(
        "search_quotes",
        "Search local registered quotations and separately labelled machine-extracted passages with BM25. Returns full stored text plus search previews, exact IDs, source versions and page locators. Use get_quote to retrieve one complete record; no semantic verification is inferred.",
        {
            "query": {
                **TEXT,
                "description": "Words or double-quoted phrase; operators are treated literally.",
                "maxLength": 500,
            },
            "source": {
                **TEXT,
                "description": "Optional exact document ID from list_documents.",
            },
            "page": PAGE,
            "size": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            "pdf_page": PDF_PAGE,
        },
    ),
    tool(
        "list_documents",
        "List indexed document versions with source IDs, citations, quote counts and extraction status. This enumerates the local archive, not external literature.",
        {"query": {**TEXT, "description": "Optional title/author terms."}},
    ),
    tool(
        "get_document",
        "Read one indexed document and its recorded passages in page/block order, with optional text or physical-page filter. Returns version metadata, page navigation and paginated passages.",
        {
            "id": {**TEXT, "description": "Exact document ID from list_documents."},
            "query": TEXT,
            "page": PAGE,
            "pdf_page": PDF_PAGE,
        },
        ("id",),
    ),
    tool(
        "get_quote",
        "Return the complete stored quotation or machine-extracted passage, citation, source hash, PDF page, bounding box and original-file URL. Machine extraction is not represented as a verified quotation.",
        {
            "id": {
                **TEXT,
                "description": "Exact passage ID from search_quotes or get_document.",
            }
        },
        ("id",),
    ),
    tool(
        "verify_quote",
        "Check supplied quote text against the local quotation corpus. Returns an exact_match, formatting_match, no_exact_match or not_found verdict, literal source wording, source/page locators and differences. When wording differs, alternatives are lexical replacement candidates, not verified claims. Preserve exact_quote when citing, inspect context and registry_verified, and resolve source_selection_required before attribution. No scientific or semantic support is inferred.",
        {
            "text": {
                **TEXT,
                "minLength": 1,
                "maxLength": 5000,
                "description": "Quotation to verify; preserve wording and punctuation.",
            },
            "source": {
                **TEXT,
                "description": "Exact document ID when checking attribution to a specific work. Without it, all indexed text is searched, including drafts.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
        },
        ("text",),
    ),
    tool(
        "get_bibliography",
        "List current publication records and source links, optionally filtered by title or author terms. Bibliographic metadata alone is not evidence that a claim is supported.",
        {"query": TEXT},
    ),
    tool(
        "index_document",
        "Append a local PDF, DOCX, TXT or Markdown document to the separate machine-extraction index and preserve original bytes. Deduplicates by SHA256, never reprocesses a known file, and never modifies verified research registries. Textless scans are rejected with an OCR-required error. Returns document ID, inserted count, duplicate flag and extraction status.",
        {
            "path": {
                **TEXT,
                "description": "Existing local PDF, DOCX, TXT or Markdown path; importing it must be authorized by the user.",
            },
            "title": TEXT,
            "authors": TEXT,
            "year": TEXT,
            "doi": TEXT,
        },
        ("path",),
        write=True,
    ),
    tool(
        "audit_references",
        "Audit every numbered bibliography reference and inline citation in a local DOCX within the archive. Checks DOI/arXiv/URL identities, registered source versions, actual file hashes and pinpoint-presence counts. Does not prove semantic support or correctness of cited page numbers.",
        {
            "document_path": {
                **TEXT,
                "description": "Absolute or archive-relative path to the DOCX to check.",
            }
        },
        ("document_path",),
    ),
)


def validate_arguments(schema: dict, raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Tool arguments must be an object")
    properties = schema["properties"]
    if set(raw) - set(properties):
        raise ValueError("Unknown tool argument")
    if any(key not in raw for key in schema["required"]):
        raise ValueError("Missing required tool argument")
    for key, value in raw.items():
        field = properties[key]
        if field["type"] == "string":
            if not isinstance(value, str) or len(value) > field.get("maxLength", 10000):
                raise ValueError("Invalid string argument: " + key)
        elif field["type"] == "integer":
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not field.get("minimum", 0) <= value <= field.get("maximum", 100000)
            ):
                raise ValueError("Invalid integer argument: " + key)
    return raw


class Server:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.initialized = False
        self.ready = False
        self._api = None

    def api(self):
        if self._api is None:
            from citation_audit.api import ResearchAPI
            from citation_audit.store import Store

            self._api = ResearchAPI(Store(self.root))
        return self._api

    def call(self, name: str, arguments: dict) -> dict:
        if name == "audit_references":
            return audit_references(self.root, arguments["document_path"])
        api = self.api()
        if name == "search_quotes":
            return api.search(**arguments)
        if name == "list_documents":
            return api.documents(**arguments)
        if name == "get_document":
            return api.document(
                arguments["id"],
                **{key: value for key, value in arguments.items() if key != "id"},
            )
        if name == "get_quote":
            return api.quote(arguments["id"])
        if name == "get_bibliography":
            return api.bibliography(**arguments)
        if name == "verify_quote":
            return api.verify_quote(**arguments)
        if name == "index_document":
            return api.index_document(**arguments)
        raise ValueError("Unknown tool")

    def receive(self, message: object) -> dict | None:
        if (
            not isinstance(message, dict)
            or message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
        ):
            return error(None, -32600, "Invalid Request")
        identifier = message.get("id")
        if "id" in message and (
            isinstance(identifier, bool) or not isinstance(identifier, (int, str))
        ):
            return error(None, -32600, "Invalid request id")
        method = message["method"]
        params = message.get("params", {})
        if not isinstance(params, dict):
            return (
                error(identifier, -32602, "Parameters must be an object")
                if "id" in message
                else None
            )
        if method == "notifications/initialized":
            self.ready = self.initialized
            return None
        if "id" not in message:
            logging.debug("Ignored client notification %s", method)
            return None
        if method == "ping":
            return result(identifier, {})
        if method == "initialize":
            if self.initialized:
                return error(identifier, -32600, "Already initialized")
            if (
                not isinstance(params.get("protocolVersion"), str)
                or not isinstance(params.get("capabilities"), dict)
                or not isinstance(params.get("clientInfo"), dict)
            ):
                return error(
                    identifier,
                    -32602,
                    "initialize requires protocolVersion, capabilities and clientInfo",
                )
            self.initialized = True
            version = (
                params["protocolVersion"]
                if params["protocolVersion"] in SUPPORTED
                else PROTOCOL
            )
            return result(
                identifier,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "citation-audit", "version": "0.1.0"},
                    "instructions": "Use verify_quote before quoting: return literal source text and locators, treat alternatives as suggestions, and resolve source ambiguity. Preserve source versions and distinguish verified quotations from machine-extracted passages. Use audit_references for mechanical coverage, never as semantic proof.",
                },
            )
        if not self.ready:
            return error(
                identifier,
                -32002,
                "Initialize and send notifications/initialized first",
            )
        if method == "tools/list":
            if params.get("cursor"):
                return error(
                    identifier, -32602, "This tool list has no continuation cursor"
                )
            return result(identifier, {"tools": list(TOOLS)})
        if method != "tools/call":
            return error(identifier, -32601, "Method not found")
        definition = next(
            (entry for entry in TOOLS if entry["name"] == params.get("name")), None
        )
        if definition is None:
            return error(identifier, -32602, "Unknown tool")
        try:
            arguments = validate_arguments(
                definition["inputSchema"], params.get("arguments", {})
            )
        except ValueError as exc:
            return error(identifier, -32602, str(exc))
        try:
            payload = self.call(definition["name"], arguments)
            return result(
                identifier,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload, ensure_ascii=False),
                        }
                    ],
                    "structuredContent": payload,
                    "isError": False,
                },
            )
        except (
            ValueError,
            KeyError,
            OSError,
            sqlite3.Error,
            zipfile.BadZipFile,
            ParseError,
            RuntimeError,
        ) as exc:
            logging.warning("Tool %s failed: %s", definition["name"], exc)
            return result(
                identifier,
                {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            )


def result(identifier: int | str, value: dict) -> dict:
    return {"jsonrpc": "2.0", "id": identifier, "result": value}


def error(identifier: int | str | None, code: int, message: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "error": {"code": code, "message": message},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    server = Server(args.root)
    for line in sys.stdin.buffer:
        try:
            if len(line) > 1024 * 1024:
                response = error(None, -32600, "Request exceeds 1 MiB")
            else:
                response = server.receive(json.loads(line))
        except (ValueError, UnicodeDecodeError) as exc:
            logging.warning("Invalid JSON-RPC input: %s", exc)
            response = error(None, -32700, "Parse error")
        if response is not None:
            sys.stdout.write(
                json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            sys.stdout.flush()


if __name__ == "__main__":
    main()
