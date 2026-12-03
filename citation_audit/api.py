"""Structured local research API shared by HTTP and MCP adapters."""

from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from citation_audit.context_models import QuoteContext
from citation_audit.context_schema import context_schema
from citation_audit.ingestion import MAX_UPLOAD_BYTES, index_bytes
from citation_audit.quote_api_schema import verification_schema
from citation_audit.store import Record, Store


def record_json(record: Record) -> dict:
    result = asdict(record)
    source_id = record.sources[0] if record.sources else record.id
    result.update(
        source_id=source_id,
        pdf_url=(
            ("/files/" + quote(source_id, safe=""))
            if record.path.lower().endswith(".pdf")
            else None
        ),
        file_url=(
            "/files/" + quote(record.image_reference or source_id, safe="")
            if (record.path or record.image_path)
            else None
        ),
        bbox=list(record.bbox) if len(record.bbox) == 4 else None,
        bbox_page_width=record.bbox_page_width or None,
        bbox_page_height=record.bbox_page_height or None,
    )
    return result


class ResearchAPI:
    def __init__(self, store: Store):
        self.store = store

    def search(
        self,
        query: str = "",
        source: str = "",
        page: int = 1,
        size: int = 20,
        pdf_page: int = 0,
    ) -> dict:
        if source and not self.store.document(source):
            raise KeyError("Unknown document")
        result = self.store.search(query, source, page, size, pdf_page)
        records = []
        for preview in result.records:
            full = self.store.get("quotes", preview.id)
            if full is None:
                raise KeyError("Quote disappeared during query: " + preview.id)
            item = record_json(full)
            item["preview"] = preview.text
            records.append(item)
        return {
            "records": records,
            "total": result.total,
            "page": result.page,
            "size": result.size,
            "query": query,
            "source": source,
            "ranking": "BM25 within each index; merged by rank score",
            "scope": "Registered verified corpus and separately labelled machine-extracted uploads",
        }

    def documents(self, query: str = "") -> dict:
        return {"documents": [record_json(r) for r in self.store.documents(query)]}

    def document(
        self, identifier: str, query: str = "", page: int = 1, pdf_page: int = 0
    ) -> dict:
        record = self.store.document(identifier)
        if record is None:
            raise KeyError("Unknown document")
        result = record_json(record)
        result["pages"] = list(
            self.store.document_pages(identifier, self.store.version())
        )
        result["contents"] = self.search(query, identifier, page, 30, pdf_page)
        return result

    def quote(self, identifier: str) -> dict:
        record = self.store.get("quotes", identifier)
        if record is None:
            raise KeyError("Unknown quote")
        return record_json(record)

    def get_quote_context(self, quote_id: str, surrounding: int = 2) -> QuoteContext:
        from citation_audit.quote_context import get_quote_context

        return get_quote_context(self.store, quote_id, surrounding)

    def bibliography(self, query: str = "") -> dict:
        return {
            "publications": [record_json(r) for r in self.store.publications(query)]
        }

    def verify_quote(self, text: str, source: str = "", limit: int = 5) -> dict:
        from citation_audit.quote_verification import verify_quote

        return verify_quote(self.store, text, source, limit)

    def search_evidence_graph(
        self,
        graph_path: str,
        problem: str = "",
        context: str = "",
        query: str = "",
        analogous_to: str = "",
        limit: int = 20,
    ) -> dict:
        from citation_audit.evidence_graph import query_graph

        if (
            not isinstance(graph_path, str)
            or not graph_path.strip()
            or len(graph_path) > 500
        ):
            raise ValueError(
                "Graph path must be a nonblank relative JSON path of at most 500 characters"
            )
        for name, value, maximum in (
            ("problem", problem, 200),
            ("context", context, 200),
            ("query", query, 5000),
            ("analogous_to", analogous_to, 200),
        ):
            if not isinstance(value, str) or len(value) > maximum:
                raise ValueError(
                    f"{name} must be a string of at most {maximum} characters"
                )
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 100
        ):
            raise ValueError("Limit must be an integer from 1 to 100")
        relative = Path(graph_path)
        resolved = (self.store.root / relative).resolve()
        if (
            relative.is_absolute()
            or not resolved.is_relative_to(self.store.root)
            or resolved.suffix.lower() != ".json"
        ):
            raise ValueError("Graph must be a JSON file within the library")
        if not resolved.is_file():
            raise KeyError("Unknown evidence graph")
        return query_graph(
            resolved,
            self.store,
            problem=problem,
            context=context,
            query=query,
            analogous_to=analogous_to,
            limit=limit,
        )

    def index_document(
        self,
        path: str,
        title: str = "",
        authors: str = "",
        year: str = "",
        doi: str = "",
    ) -> dict:
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise ValueError("Document path must identify an existing regular file")
        if source.stat().st_size > MAX_UPLOAD_BYTES:
            raise ValueError("Document exceeds the 50 MB limit")
        return index_bytes(
            self.store, source.name, source.read_bytes(), title, authors, year, doi
        )

    def upload(self, filename: str, data: bytes, **metadata: str) -> dict:
        return index_bytes(self.store, filename, data, **metadata)


def openapi_document() -> dict:
    integer = {"type": "integer", "minimum": 1}
    text = {"type": "string"}
    nullable_text = {"type": ["string", "null"]}
    record = {
        "type": "object",
        "required": [
            "id",
            "text",
            "title",
            "locator",
            "source_id",
            "sha256",
            "verification",
        ],
        "properties": {
            name: text
            for name in (
                "id",
                "text",
                "title",
                "citation",
                "url",
                "path",
                "sha256",
                "locator",
                "source_id",
                "verification",
                "status",
                "preview",
            )
        },
    }
    record["properties"].update(
        {
            "pdf_page": {"type": "integer", "minimum": 0},
            "pdf_url": nullable_text,
            "file_url": nullable_text,
            "bbox": {
                "type": ["array", "null"],
                "items": {"type": "number"},
                "minItems": 4,
                "maxItems": 4,
                "description": "Poppler page points from top-left, [xMin,yMin,xMax,yMax]; null without a recorded region.",
            },
            "bbox_page_width": {"type": ["number", "null"]},
            "bbox_page_height": {"type": ["number", "null"]},
            "sources": {"type": "array", "items": text},
        }
    )
    record_ref = {"$ref": "#/components/schemas/Record"}
    search = {
        "type": "object",
        "required": ["records", "total", "page", "size"],
        "properties": {
            "records": {"type": "array", "items": record_ref},
            "total": {"type": "integer", "minimum": 0},
            "page": integer,
            "size": integer,
            "query": text,
            "source": text,
            "ranking": text,
            "scope": text,
        },
    }

    def parameter(name: str, schema: dict = text, location: str = "query") -> dict:
        return {
            "name": name,
            "in": location,
            "required": location == "path",
            "schema": schema,
        }

    def response(schema: dict) -> dict:
        return {
            "description": "Successful response",
            "content": {"application/json": {"schema": schema}},
        }

    error = {
        "description": "Request could not be completed",
        "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/Error"}}
        },
    }

    def get(operation: str, description: str, schema: dict, params: list) -> dict:
        return {
            "operationId": operation,
            "description": description,
            "parameters": params,
            "responses": {
                "200": response(schema),
                "400": error,
                "404": error,
                "500": error,
            },
        }

    upload = {
        "type": "object",
        "required": ["file"],
        "properties": {
            "file": {
                "type": "string",
                "format": "binary",
                "description": "PDF, DOCX, TXT or MD; at most 50 MB",
            },
            "title": text,
            "authors": text,
            "year": {"type": "string", "pattern": "^([0-9]{4})?$"},
            "doi": text,
        },
    }
    indexed = {
        "type": "object",
        "required": ["document_id", "inserted", "duplicate", "verification", "status"],
        "properties": {
            "document_id": text,
            "inserted": {"type": "integer", "minimum": 0},
            "duplicate": {"type": "boolean"},
            "sha256": text,
            "verification": text,
            "status": text,
        },
    }
    document = {
        "allOf": [
            record_ref,
            {
                "type": "object",
                "properties": {
                    "pages": {"type": "array", "items": integer},
                    "contents": {"$ref": "#/components/schemas/SearchResult"},
                },
            },
        ]
    }
    paths = {
        "/api/verify-quote": {
            "post": {
                "operationId": "verifyQuote",
                "description": "Compare a supplied quotation with stored source text. Return literal matches or lexical replacement candidates, source locators, differences and extraction provenance. Similarity does not establish semantic support.",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["text"],
                                "additionalProperties": False,
                                "properties": {
                                    "text": {
                                        "type": "string",
                                        "minLength": 1,
                                        "maxLength": 5000,
                                    },
                                    "source": {
                                        "type": "string",
                                        "description": "Optional exact document ID.",
                                    },
                                    "limit": {
                                        "type": "integer",
                                        "minimum": 1,
                                        "maximum": 10,
                                        "default": 5,
                                    },
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "200": response(verification_schema()),
                    "400": error,
                    "403": error,
                    "404": error,
                    "413": error,
                    "415": error,
                    "500": error,
                },
            },
        },
        "/api/search": {
            "get": get(
                "searchQuotes",
                "Search exact stored quotations and machine-extracted uploads using BM25. Text is full stored text; preview is separately abbreviated.",
                {"$ref": "#/components/schemas/SearchResult"},
                [
                    parameter("q"),
                    parameter("source"),
                    parameter("page", integer),
                    parameter(
                        "size", {"type": "integer", "minimum": 1, "maximum": 100}
                    ),
                    parameter("pdf_page", integer),
                ],
            )
        },
        "/api/documents": {
            "get": get(
                "listDocuments",
                "List indexed document versions.",
                {
                    "type": "object",
                    "properties": {"documents": {"type": "array", "items": record_ref}},
                },
                [parameter("q")],
            ),
            "post": {
                "operationId": "indexDocument",
                "description": "Append original bytes and machine-extracted text to the separate staging index. Duplicate SHA256 is skipped. Does not confer verified transcription status. Loopback and same-origin only.",
                "requestBody": {
                    "required": True,
                    "content": {"multipart/form-data": {"schema": upload}},
                },
                "responses": {
                    "201": response(indexed),
                    "200": response(indexed),
                    "400": error,
                    "403": error,
                    "413": error,
                    "415": error,
                    "422": error,
                    "500": error,
                },
            },
        },
        "/api/documents/{id}": {
            "get": get(
                "getDocument",
                "Read a document version and its indexed content in page/block order.",
                document,
                [
                    parameter("id", text, "path"),
                    parameter("q"),
                    parameter("page", integer),
                    parameter("pdf_page", integer),
                ],
            )
        },
        "/api/quotes/{id}/context": {
            "get": get(
                "getQuoteContext",
                "Retrieve a literal source-bound context window with current source hash validation. Does not infer scientific support or complete source coverage.",
                context_schema(),
                [
                    parameter("id", text, "path"),
                    parameter(
                        "surrounding",
                        {"type": "integer", "minimum": 0, "maximum": 10, "default": 2},
                    ),
                ],
            )
        },
        "/api/quotes/{id}": {
            "get": get(
                "getQuote",
                "Read exact stored text, source version, physical PDF page and optional highlight region.",
                record_ref,
                [parameter("id", text, "path")],
            )
        },
        "/api/evidence-graph": {
            "get": get(
                "searchEvidenceGraph",
                "Validate declared evidence-graph structure and literal provenance, then search claims or analogy candidates. Declared semantic reviews are not promoted or established by this check.",
                {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "enum": ["valid", "invalid"]},
                        "validation": {
                            "type": "object",
                            "properties": {
                                "semantic_support": {
                                    "const": "not_assessed_by_validator"
                                }
                            },
                        },
                        "claims": {"type": "array", "items": {"type": "object"}},
                        "analogy_candidates": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                    },
                },
                [
                    {
                        **parameter(
                            "graph_path",
                            {"type": "string", "minLength": 1, "maxLength": 500},
                        ),
                        "required": True,
                    },
                    *(
                        parameter(name, {"type": "string", "maxLength": 200})
                        for name in ("problem", "context", "analogous_to")
                    ),
                    parameter("query", {"type": "string", "maxLength": 5000}),
                    parameter(
                        "limit",
                        {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 100,
                            "default": 20,
                        },
                    ),
                ],
            )
        },
        "/api/bibliography": {
            "get": get(
                "getBibliography",
                "List bibliographic records and uploaded metadata.",
                {
                    "type": "object",
                    "properties": {
                        "publications": {"type": "array", "items": record_ref}
                    },
                },
                [parameter("q")],
            )
        },
        "/files/{id}": {
            "get": {
                "operationId": "getSourceFile",
                "description": "Read an allowlisted registered source file. Supports a single explicit byte Range.",
                "parameters": [
                    parameter("id", text, "path"),
                    parameter("Range", text, "header"),
                ],
                "responses": {
                    "200": {
                        "description": "Original bytes",
                        "content": {"application/octet-stream": {}},
                    },
                    "206": {
                        "description": "Partial bytes",
                        "content": {"application/octet-stream": {}},
                    },
                    "404": error,
                    "416": error,
                },
            }
        },
        "/openapi.json": {
            "get": get(
                "getOpenAPI", "Read this OpenAPI 3.1 contract.", {"type": "object"}, []
            )
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Citation Audit API", "version": "1.1.0"},
        "servers": [{"url": "/"}],
        "paths": paths,
        "components": {
            "schemas": {
                "Record": record,
                "SearchResult": search,
                "Error": {
                    "type": "object",
                    "required": ["error"],
                    "properties": {"error": text},
                },
            }
        },
    }
