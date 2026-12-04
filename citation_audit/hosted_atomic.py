"""One uploaded source and one existing research operation, with no retained links."""

from pathlib import Path
from typing import TypedDict

from citation_audit.hosted_library import account_library
from citation_audit.hosted_tools import SAFE_NAMES, check_arguments, execute
from citation_audit.mcp_server import Server


class Operation(TypedDict):
    name: str
    arguments: dict[str, object]


class ProcessRequest(TypedDict):
    upload: dict[str, object]
    operation: Operation


def upload_request(arguments: dict[str, object]) -> ProcessRequest:
    raw: dict[str, object] = {
        "upload": {key: value for key, value in arguments.items() if key != "operation"}
    }
    if "operation" in arguments:
        raw["operation"] = arguments["operation"]
    return check_process(raw)


def check_process(raw: object) -> ProcessRequest:
    if not isinstance(raw, dict) or set(raw) - {"upload", "operation"}:
        raise ValueError("Expected upload and optional operation")
    upload = check_arguments("upload_document", raw.get("upload"))
    if "operation" in upload:
        raise ValueError("Operation belongs beside upload, not inside it")
    operation = raw.get("operation", {"name": "get_document", "arguments": {}})
    if (
        not isinstance(operation, dict)
        or set(operation) != {"name", "arguments"}
        or not isinstance(operation["name"], str)
        or operation["name"] not in SAFE_NAMES
        or not isinstance(operation["arguments"], dict)
    ):
        raise ValueError("Expected an existing research operation")
    arguments = dict(operation["arguments"])
    name = operation["name"]
    if name in ("get_quote", "get_quote_context"):
        literal = arguments.pop("quote_text", None)
        page = arguments.pop("pdf_page", 0)
        if not isinstance(literal, str) or not literal or len(literal) > 20000:
            raise ValueError("A literal quote_text is required")
        if (
            isinstance(page, bool)
            or not isinstance(page, int)
            or not 0 <= page <= 100000
        ):
            raise ValueError("Invalid PDF page")
        identifier = "id" if name == "get_quote" else "quote_id"
        if identifier in arguments:
            raise ValueError("Previous quote IDs cannot be reused")
        check_arguments(name, {**arguments, identifier: "current-upload"})
    elif name == "get_document":
        check_arguments(name, {"id": "current-upload", **arguments})
    else:
        check_arguments(name, arguments)
    return {
        "upload": upload,
        "operation": {"name": name, "arguments": dict(operation["arguments"])},
    }


def without_file_links(value: object) -> object:
    """Keep scientific content and provenance; remove ephemeral storage access."""
    if isinstance(value, dict):
        return {
            key: without_file_links(item)
            for key, item in value.items()
            if key != "path"
            and not key.endswith("_path")
            and key not in ("file_url", "pdf_url", "preview_url", "image_url")
            and not (
                key.endswith("url")
                and isinstance(item, str)
                and item.startswith(("/files/", "/api/", "file://"))
            )
        }
    if isinstance(value, (list, tuple)):
        return [without_file_links(item) for item in value]
    return value


def execute_atomic(storage: Path, account: str, raw: object) -> dict[str, object]:
    payload = check_process(raw)
    imported = execute(storage, account, "upload_document", payload["upload"])
    document_id = imported["document_id"]
    if not isinstance(document_id, str):
        raise ValueError("Invalid upload identity")
    operation = payload["operation"]
    name, arguments = operation["name"], dict(operation["arguments"])
    store = account_library(storage, account)
    if name in ("get_quote", "get_quote_context"):
        literal = arguments.pop("quote_text")
        pdf_page = arguments.pop("pdf_page", 0)
        if not isinstance(literal, str) or not isinstance(pdf_page, int):
            raise ValueError("Invalid literal quote selector")
        matches: list[str] = []
        page = 1
        while True:
            batch = store.search(
                "", source=document_id, pdf_page=pdf_page, page=page, size=100
            )
            matches.extend(
                record.id for record in batch.records if literal in record.text
            )
            if len(matches) > 1 or page * 100 >= batch.total:
                break
            page += 1
        if len(matches) != 1:
            raise ValueError("quote_text must match exactly one indexed passage")
        arguments["id" if name == "get_quote" else "quote_id"] = matches[0]
    elif name in ("get_document", "search_quotes", "verify_quote"):
        identifier = "id" if name == "get_document" else "source"
        if identifier in arguments and arguments[identifier] != document_id:
            raise ValueError("Previous source IDs cannot be reused")
        arguments[identifier] = document_id
    result = Server(store.root).call(name, arguments)
    cleaned = without_file_links(result)
    if not isinstance(cleaned, dict):
        raise ValueError("Invalid research result")
    return cleaned
