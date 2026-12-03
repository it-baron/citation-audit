"""MCP 2025-11-25 stdio server for the local research archive."""

import argparse
import json
import logging
import sqlite3
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree.ElementTree import ParseError

from citation_audit.connection import (
    ConnectionReady,
    SetupRequired,
    configure_connection,
    connection_status,
    default_connection_path,
    resolve_connection,
)
from citation_audit.reference_audit import audit_references

if TYPE_CHECKING:
    from citation_audit.api import ResearchAPI

PROTOCOL = "2025-11-25"
SUPPORTED = (PROTOCOL, "2025-06-18")
ROOT = Path.cwd()
TEXT = {"type": "string"}
PAGE = {
    "type": "integer",
    "minimum": 1,
    "maximum": 100000,
    "default": 1,
    "description": "Result-page number starting at 1; separate from a physical PDF page.",
}
PDF_PAGE = {
    "type": "integer",
    "minimum": 0,
    "maximum": 100000,
    "default": 0,
    "description": "Physical PDF page starting at 1; 0 includes every page. Printed page labels can differ.",
}


def tool(
    name: str,
    description: str,
    properties: dict,
    required: tuple[str, ...] = (),
    write: bool = False,
) -> dict:
    return {
        "name": name,
        "title": name.replace("_", " ").capitalize(),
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
        "Search stored quotations and machine-extracted excerpts by words or phrases in the connected library. BM25 ranks matching passages; returns full text, search previews, exact IDs, source versions and page locators. Use for topic discovery before choosing a candidate quotation. Read one result with get_quote, inspect surrounding text with get_quote_context, or compare supplied wording with verify_quote. Search ranking does not verify a claim.",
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
            "size": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 20,
                "description": "Maximum matching passages per result page, from 1 to 100.",
            },
            "pdf_page": PDF_PAGE,
        },
    ),
    tool(
        "list_documents",
        "List the inventory of indexed document versions with source IDs, citation metadata and extraction status. Use when choosing an existing document before reading its contents with get_document. This enumerates the connected library; it does not search external literature or import files.",
        {"query": {**TEXT, "description": "Optional title/author terms."}},
    ),
    tool(
        "get_document",
        "Read one indexed document and its recorded contents, optionally filtered by text or physical PDF page. Returns version metadata, page navigation and paginated passages. Use after list_documents to inspect a source; use get_quote for one passage record or get_quote_context for neighboring text and source validation. Machine extraction is not verified transcription.",
        {
            "id": {**TEXT, "description": "Exact document ID from list_documents."},
            "query": {
                **TEXT,
                "description": "Optional words or double-quoted phrase within this document; empty includes all recorded passages.",
            },
            "page": PAGE,
            "pdf_page": PDF_PAGE,
        },
        ("id",),
    ),
    tool(
        "get_quote",
        "Retrieve one complete stored quotation or extracted excerpt by its exact identifier. Returns literal record text, citation, stored source hash, PDF page locator and bounding box when recorded, and original-file URL. Use after search_quotes or get_document when the passage ID is known. Use get_quote_context to add neighboring passages and check current source bytes. Machine-extracted wording is not verified transcription.",
        {
            "id": {
                **TEXT,
                "description": "Exact passage ID from search_quotes or get_document.",
            }
        },
        ("id",),
    ),
    tool(
        "get_quote_context",
        "Retrieve a quotation by exact ID with complete literal text, source bibliography, original-file access, current source SHA256 validation and surrounding indexed passages in recorded source order. Resolve ambiguous or unverified provenance before attribution. Use the returned next_steps to read methods, results and limitations, then assess claim support separately. Use get_quote when only the stored record is needed. A window is not the whole source and this tool does not judge scientific support.",
        {
            "quote_id": {
                **TEXT,
                "minLength": 1,
                "maxLength": 500,
                "description": "Exact passage ID from search_quotes, get_document or verify_quote.",
            },
            "surrounding": {
                "type": "integer",
                "minimum": 0,
                "maximum": 10,
                "default": 2,
                "description": "Maximum adjacent indexed passages on each side.",
            },
        },
        ("quote_id",),
    ),
    tool(
        "verify_quote",
        "Check supplied quote text against the connected quotation corpus. Returns an exact_match, formatting_match, no_exact_match or not_found verdict, literal source wording, source/page locators and differences. When wording differs, alternatives are lexical replacement candidates, not verified claims. Preserve exact_quote when citing, inspect registry_verified, resolve source_selection_required before attribution, and use get_quote_context to read the source context. No scientific or semantic support is inferred.",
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
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10,
                "default": 5,
                "description": "Maximum exact or nearby quotation candidates to return, from 1 to 10; not a confidence threshold.",
            },
        },
        ("text",),
    ),
    tool(
        "search_evidence_graph",
        "Validate a library-relative evidence graph's structure and literal source provenance, then retrieve claims by problem/context/query or declared analogy candidates. Every relation retains its declared rationale, evidence and review status. Validation is not a scientific-support judgment and never promotes proposed relations to reviewed.",
        {
            "graph_path": {
                **TEXT,
                "minLength": 1,
                "maxLength": 500,
                "description": "Relative path to a graph JSON file inside the selected library.",
            },
            **{
                name: {**TEXT, "maxLength": 200}
                for name in ("problem", "context", "analogous_to")
            },
            "query": {**TEXT, "maxLength": 5000},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        },
        ("graph_path",),
    ),
    tool(
        "get_bibliography",
        "List publication bibliography records, including recorded authors, titles, dates and source links, optionally filtered by title or author terms. Use when preparing references. To read indexed source contents, use get_document with a document ID obtained from list_documents. Bibliographic metadata alone is not evidence that a claim is supported.",
        {
            "query": {
                **TEXT,
                "description": "Optional terms filtering indexed publication records; leave empty to list available records.",
            }
        },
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


SETUP_TOOLS = (
    tool(
        "get_library_connection",
        "Read the active local library connection or actionable setup_required status. Does not initialize a library, scan folders or import sources.",
        {},
    ),
    tool(
        "configure_library",
        "Select an explicit local library folder and save the connection on this computer. Use create only after the user chooses a new library; connect validates an existing library without changing its databases. An optional policy selects a legacy registry directory. A successful selection applies immediately; a failed change preserves the previous connection. Ask for the folder and create/connect choice when not supplied.",
        {
            "mode": {**TEXT, "enum": ["create", "connect"]},
            "library_path": {
                **TEXT,
                "minLength": 1,
                "description": "Explicit absolute local library folder selected by the user.",
            },
            "policy_path": {
                **TEXT,
                "minLength": 1,
                "description": "Optional absolute local audit policy selecting registry_data.",
            },
        },
        ("mode", "library_path"),
        write=True,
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
            if (
                not isinstance(value, str)
                or len(value) > field.get("maxLength", 10000)
                or ("enum" in field and value not in field["enum"])
            ):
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
    def __init__(
        self,
        root: Path | None,
        data_dir: Path | None = None,
        *,
        connection_config: Path | None = None,
    ):
        if root is not None and connection_config is not None:
            raise ValueError("Explicit root cannot be combined with configured mode")
        self.root = root.resolve() if root is not None else None
        self.data_dir = (
            data_dir.resolve()
            if data_dir is not None
            else (self.root / "data" if self.root is not None else None)
        )
        self.connection_config = (
            (connection_config or default_connection_path()) if root is None else None
        )
        self.initialized = False
        self.ready = False
        self._api: ResearchAPI | None = None
        self._connection: ConnectionReady | SetupRequired | None = None
        self.tools: tuple[dict, ...] = TOOLS
        if self.connection_config is not None:
            self.tools += SETUP_TOOLS
            self._refresh_connection()

    def _activate_connection(self, selection: ConnectionReady | SetupRequired) -> None:
        if isinstance(selection, ConnectionReady):
            root, data = (
                selection.connection.library_root,
                selection.connection.data_dir,
            )
            if (self.root, self.data_dir) != (root, data):
                self._api = None
            self.root, self.data_dir = root, data
            self._connection = selection

    def _refresh_connection(self) -> None:
        assert self.connection_config is not None
        selection = resolve_connection(self.connection_config)
        if isinstance(selection, SetupRequired):
            self.root, self.data_dir, self._api = None, None, None
            self._connection = selection
        else:
            self._activate_connection(selection)

    def api(self):
        if self.root is None:
            raise ValueError("Library setup required; use configure_library first")
        if self._api is None:
            from citation_audit.api import ResearchAPI
            from citation_audit.store import Store

            self._api = ResearchAPI(Store(self.root, self.data_dir))
        return self._api

    def call(self, name: str, arguments: dict) -> dict:
        if self.connection_config is not None:
            self._refresh_connection()
            assert self._connection is not None
            if name == "get_library_connection":
                return dict(connection_status(self._connection))
            if name == "configure_library":
                selection = configure_connection(
                    arguments["mode"],
                    Path(arguments["library_path"]),
                    self.connection_config,
                    (
                        Path(arguments["policy_path"])
                        if "policy_path" in arguments
                        else None
                    ),
                )
                self._activate_connection(selection)
                return dict(connection_status(selection))
            if self.root is None:
                return dict(connection_status(self._connection))
        assert self.root is not None
        if name == "audit_references":
            return audit_references(
                self.root, arguments["document_path"], data_dir=self.data_dir
            )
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
        if name == "get_quote_context":
            return api.get_quote_context(**arguments)
        if name == "get_quote":
            return api.quote(arguments["id"])
        if name == "search_evidence_graph":
            return api.search_evidence_graph(**arguments)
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
        assert isinstance(identifier, (int, str))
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
                    "serverInfo": {"name": "citation-audit", "version": "0.2.0"},
                    "instructions": (
                        "Use get_library_connection first; when setup_required, ask for create/connect and an explicit folder, then use configure_library. "
                        if self.connection_config is not None
                        else ""
                    )
                    + "After finding a passage, use get_quote_context to read its source context, provenance and current hash validation. Follow next_steps to inspect methods, results and limitations before judging claim support. Use verify_quote for literal wording and preserve exact_quote. Resolve source ambiguity and distinguish machine extraction from verified transcription. Mechanical matches are not semantic proof.",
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
            return result(identifier, {"tools": list(self.tools)})
        if method != "tools/call":
            return error(identifier, -32601, "Method not found")
        definition = next(
            (entry for entry in self.tools if entry["name"] == params.get("name")), None
        )
        if definition is None:
            return error(identifier, -32602, "Unknown tool")
        try:
            arguments = validate_arguments(
                definition["inputSchema"], params.get("arguments", {})
            )
            # Existing library tools report empty values as tool errors.
            if definition["name"] == "configure_library" and any(
                not arguments[key]
                for key in ("library_path", "policy_path")
                if key in arguments
            ):
                raise ValueError("Library and policy paths cannot be empty")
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
                    "isError": payload.get("status") == "setup_required"
                    and definition["name"] != "get_library_connection",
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
    parser.add_argument("--root", type=Path)
    parser.add_argument(
        "--configured",
        action="store_true",
        help="Use saved library connection and expose setup tools",
    )
    parser.add_argument(
        "--connection-config",
        type=Path,
        help="Explicit connection file for configured mode",
    )
    parser.add_argument(
        "--policy",
        type=Path,
        help="Optional policy selecting the library registry directory",
    )
    args = parser.parse_args()
    if args.configured and (args.root is not None or args.policy is not None):
        parser.error("--configured cannot be combined with --root or --policy")
    if args.connection_config is not None and not args.configured:
        parser.error("--connection-config requires --configured")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    root = args.root or ROOT
    data_dir = None
    if args.policy is not None:
        from citation_audit.policy import read_policy

        data_dir = root.expanduser().resolve() / read_policy(args.policy).registry_data
    server = (
        Server(None, connection_config=args.connection_config)
        if args.configured
        else Server(root, data_dir)
    )
    response: dict | None = None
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
