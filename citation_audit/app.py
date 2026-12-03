"""Local quotation viewer and append-only staging API."""

import argparse
import json
import logging
import mimetypes
import re
import sqlite3
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from citation_audit import views
from citation_audit.api import ResearchAPI, openapi_document
from citation_audit.ingestion import MAX_UPLOAD_BYTES
from citation_audit.store import Store

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = Path.cwd()


def positive_int(value: str, default: int = 1, maximum: int = 100000) -> int:
    if not value:
        return default
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= maximum:
        raise ValueError("Invalid page")
    return int(value)


class ViewerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: Store):
        super().__init__(address, Handler)
        self.store = store
        self.api = ResearchAPI(store)


class Handler(BaseHTTPRequestHandler):
    server: ViewerServer

    def headers_in(self, name: str) -> str:
        return self.headers.get(name, "")

    def send_headers(self, status: int, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; connect-src 'self'; font-src 'self' blob: data:; worker-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'",
        )
        self.send_header("Vary", "HX-Request, HX-History-Restore-Request")

    def respond(self, payload: bytes, content_type: str, status: int = 200) -> None:
        self.send_headers(status, content_type, len(payload))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def json(self, value: object, status: int = 200) -> None:
        self.respond(
            json.dumps(value, ensure_ascii=False).encode(),
            "application/json; charset=utf-8",
            status,
        )

    def html(
        self, title: str, body: str, active: str = "quotes", status: int = 200
    ) -> None:
        partial = (
            self.headers_in("HX-Request") == "true"
            and self.headers_in("HX-History-Restore-Request") != "true"
        )
        self.respond(
            views.layout(title, body, active, partial).encode(),
            "text/html; charset=utf-8",
            status,
        )

    def fail(self, message: str, status: int) -> None:
        if self.path.startswith("/api/") or self.path.startswith("/openapi.json"):
            if self.headers_in(
                "HX-Request"
            ) == "true" or "text/html" in self.headers_in("Accept"):
                self.respond(
                    ('<p role="alert">' + views.e(message) + "</p>").encode(),
                    "text/html; charset=utf-8",
                    status,
                )
            else:
                self.json({"error": message}, status)
        else:
            self.html("Request failed", views.heading(message), status=status)

    def local_request(self, mutation: bool = False) -> bool:
        host = urlsplit("//" + self.headers_in("Host")).hostname
        if host not in ("127.0.0.1", "localhost", "::1"):
            return False
        if mutation:
            origin = self.headers_in("Origin")
            if origin and origin != "http://" + self.headers_in("Host"):
                return False
            if self.headers_in("Sec-Fetch-Site") == "cross-site":
                return False
        return True

    def file(self, path: Path) -> None:
        size = path.stat().st_size
        start, end = 0, size - 1
        requested = self.headers_in("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
            if not match:
                self.fail("Unsupported byte range", 416)
                return
            start = int(match.group(1))
            end = min(int(match.group(2)), end) if match.group(2) else end
            if not 0 <= start <= end < size:
                self.fail("Byte range is outside the file", 416)
                return
        media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        media = {".mjs": "application/javascript", ".wasm": "application/wasm"}.get(
            path.suffix.lower(), media
        )
        if path.suffix.lower() in (".md", ".txt", ".json"):
            media = "text/plain; charset=utf-8"
        self.send_headers(206 if requested else 200, media, max(0, end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if path.suffix.lower() in (".docx", ".xlsx"):
            self.send_header("Content-Disposition", "attachment")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = max(0, end - start + 1)
            while remaining:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_GET(self) -> None:
        try:
            if not self.local_request():
                self.fail("This service is local only", 403)
                return
            self.route()
        except (BrokenPipeError, ConnectionResetError) as error:
            logging.info("Viewer client disconnected: %s", error)
        except KeyError as error:
            self.fail(str(error).strip("'"), 404)
        except ValueError as error:
            logging.warning("Invalid viewer request: %s", error)
            self.fail(str(error), 400)
        except (OSError, sqlite3.Error, RuntimeError) as error:
            logging.exception("Viewer request failed: %s", error)
            self.fail("Unable to read the research archive; see the server log", 500)

    def route(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        params = parse_qs(parsed.query, keep_blank_values=True)
        query = params.get("q", [""])[0][:500]
        page = positive_int(params.get("page", [""])[0])
        pdf_page = positive_int(params.get("pdf_page", [""])[0], default=0)
        store, api = self.server.store, self.server.api
        if path == "/openapi.json":
            self.json(openapi_document())
            return
        if path == "/verify-quote":
            text = params.get("text", [""])[0]
            source = params.get("source", [""])[0]
            limit = positive_int(params.get("limit", [""])[0], default=5, maximum=10)
            result = api.verify_quote(text, source, limit) if "text" in params else None
            self.html(
                "Verify quote",
                views.verify_quote(store.documents(), result, text, source, limit),
                "verify",
            )
            return
        if path == "/api/search":
            self.json(
                api.search(
                    query,
                    params.get("source", [""])[0],
                    page,
                    positive_int(params.get("size", [""])[0], default=20, maximum=100),
                    pdf_page,
                )
            )
            return
        if path == "/api/documents":
            self.json(api.documents(query))
            return
        if path == "/api/evidence-graph":
            allowed = {
                "graph_path",
                "problem",
                "context",
                "query",
                "analogous_to",
                "limit",
            }
            if set(params) - allowed or any(
                len(values) != 1 for values in params.values()
            ):
                raise ValueError("Unknown or repeated graph query parameter")
            raw_limit = params.get("limit", ["20"])[0]
            if not raw_limit.isascii() or not raw_limit.isdigit():
                raise ValueError("Limit must be an integer from 1 to 100")
            arguments = {
                name: params.get(name, [""])[0] for name in allowed - {"limit"}
            }
            self.json(api.search_evidence_graph(**arguments, limit=int(raw_limit)))
            return
        if path == "/api/bibliography":
            self.json(api.bibliography(query))
            return
        if path.startswith("/api/documents/"):
            self.json(
                api.document(
                    path.removeprefix("/api/documents/"), query, page, pdf_page
                )
            )
            return
        if path.startswith("/api/quotes/") and path.endswith("/context"):
            if set(params) - {"surrounding"} or len(params.get("surrounding", [])) > 1:
                raise ValueError("Only one surrounding parameter is accepted")
            raw_surrounding = params.get("surrounding", ["2"])[0]
            if not raw_surrounding.isascii() or not raw_surrounding.isdigit():
                raise ValueError("Surrounding must be an integer from 0 to 10")
            identifier = path.removeprefix("/api/quotes/").removesuffix("/context")
            self.json(api.get_quote_context(identifier, int(raw_surrounding)))
            return
        if path.startswith("/api/quotes/"):
            self.json(api.quote(path.removeprefix("/api/quotes/")))
            return
        if path.startswith("/static/"):
            name = path.removeprefix("/static/")
            exact = {
                "style.css",
                "app.js",
                "htmx-2.0.11.min.js",
                "pdf.min.mjs",
                "pdf.worker.min.mjs",
                "pdf-preview.js",
                "pdf-highlight.mjs",
            }
            asset = (HERE / "static" / name).resolve()
            safe_dir = any(
                asset.is_relative_to(HERE / "static/pdfjs" / part)
                for part in ("standard_fonts", "cmaps", "wasm")
            )
            if (name in exact or safe_dir) and asset.is_file():
                self.file(asset)
                return
        elif path == "/upload":
            self.html("Upload documents", views.upload_page(), "upload")
            return
        elif path == "/":
            source = params.get("source", [""])[0]
            documents = store.documents()
            if source and not any(d.id == source for d in documents):
                raise ValueError("Unknown document")
            self.html(
                "Search quotes",
                views.search_page(
                    query, source, store.search(query, source, page), documents
                ),
            )
            return
        elif path == "/documents":
            self.html(
                "Documents",
                views.documents_page(query, store.documents(query)),
                "documents",
            )
            return
        elif path == "/bibliography":
            self.html(
                "Bibliography",
                views.bibliography_page(
                    query, store.publications(query), store.documents()
                ),
                "bibliography",
            )
            return
        elif path.startswith("/documents/"):
            identifier = path.removeprefix("/documents/")
            document = store.document(identifier)
            if document:
                self.html(
                    document.title,
                    views.document_page(
                        document,
                        query,
                        store.search(
                            query, identifier, page, size=30, pdf_page=pdf_page
                        ),
                        store.document_pages(identifier, store.version()),
                        pdf_page,
                    ),
                    "documents",
                )
                return
        elif path.startswith("/quotes/"):
            record = store.get("quotes", path.removeprefix("/quotes/"))
            if record:
                self.html("Quote - " + record.title, views.quote_page(record))
                return
        elif path.startswith("/files/"):
            file = store.source_file(path.removeprefix("/files/"))
            if file:
                self.file(file)
                return
        self.fail("Record or source file not found", 404)

    def do_HEAD(self) -> None:
        self.do_GET()

    def verify_quote_json(self) -> None:
        try:
            if (
                self.headers_in("Content-Type").split(";", 1)[0].strip().lower()
                != "application/json"
            ):
                self.fail("Use application/json", 415)
                return
            raw_length = self.headers_in("Content-Length")
            if raw_length.isdigit() and int(raw_length) > 65536:
                self.fail("Quote request exceeds 64 KiB", 413)
                return
            length = positive_int(raw_length, default=0, maximum=65536)
            if not length:
                raise ValueError("A nonempty JSON body with Content-Length is required")
            self.connection.settimeout(30)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete JSON body")
            arguments = json.loads(body)
            if not isinstance(arguments, dict) or set(arguments) - {
                "text",
                "source",
                "limit",
            }:
                raise ValueError("Expected text, optional source and limit fields")
            if "text" not in arguments:
                raise ValueError("Missing required field: text")
            self.json(self.server.api.verify_quote(**arguments))
        except KeyError as error:
            self.fail(str(error).strip("'"), 404)
        except (ValueError, UnicodeError) as error:
            logging.warning("Quote check rejected: %s", error)
            self.fail(str(error), 400)
        except (OSError, sqlite3.Error, RuntimeError) as error:
            logging.exception("Quote check failed: %s", error)
            self.fail("Unable to read the quotation corpus; see the server log", 500)

    def do_POST(self) -> None:
        try:
            if not self.local_request(mutation=True):
                self.fail("Cross-origin or non-local requests are not allowed", 403)
                return
            if urlsplit(self.path).path == "/api/verify-quote":
                self.verify_quote_json()
                return
            if urlsplit(self.path).path != "/api/documents":
                self.fail("Method not allowed", 405)
                return
            raw_length = self.headers_in("Content-Length")
            if (
                raw_length.isdigit()
                and int(raw_length) > MAX_UPLOAD_BYTES + 1024 * 1024
            ):
                self.fail("Upload exceeds the 50 MB limit", 413)
                return
            length = positive_int(
                raw_length, default=0, maximum=MAX_UPLOAD_BYTES + 1024 * 1024
            )
            if not length:
                self.fail(
                    "A nonempty multipart body with Content-Length is required", 400
                )
                return
            content_type = self.headers_in("Content-Type")
            if not content_type.startswith("multipart/form-data;"):
                self.fail("Use multipart/form-data with a file field", 415)
                return
            self.connection.settimeout(30)
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete upload")
            message = BytesParser(policy=policy.default).parsebytes(
                (
                    "Content-Type: " + content_type + "\r\nMIME-Version: 1.0\r\n\r\n"
                ).encode()
                + body
            )
            if not message.is_multipart():
                raise ValueError("Invalid multipart boundary")
            fields, files = {}, []
            for part in message.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if name == "file":
                    files.append(
                        (
                            part.get_filename() or "",
                            part.get_payload(decode=True) or b"",
                        )
                    )
                elif name in ("title", "authors", "year", "doi"):
                    if name in fields:
                        raise ValueError("Repeated metadata field")
                    fields[name] = (
                        (part.get_payload(decode=True) or b"").decode("utf-8").strip()
                    )
                else:
                    raise ValueError("Unknown upload field")
            if len(files) != 1:
                raise ValueError("Exactly one file field is required")
            result = self.server.api.upload(*files[0], **fields)
            status = 200 if result["duplicate"] else 201
            if self.headers_in(
                "HX-Request"
            ) == "true" or "text/html" in self.headers_in("Accept"):
                label = (
                    "Already indexed"
                    if result["duplicate"]
                    else "Indexed as machine-extracted text"
                )
                link = views.document_url(result["document_id"])
                self.respond(
                    f'<p>{label}. <a href="{views.e(link)}">Open document</a></p>'.encode(),
                    "text/html; charset=utf-8",
                    status,
                )
            else:
                self.json(result, status)
        except (ValueError, UnicodeError) as error:
            logging.warning("Upload rejected: %s", error)
            self.fail(str(error), 422)
        except (OSError, sqlite3.Error, RuntimeError) as error:
            logging.exception("Upload failed: %s", error)
            self.fail("Unable to index this document; see the server log", 500)

    def reject_mutation(self) -> None:
        self.fail("Updates and deletion are not supported", 405)

    do_PUT = reject_mutation
    do_PATCH = reject_mutation
    do_DELETE = reject_mutation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    server = ViewerServer((args.host, args.port), Store(args.root))
    logging.info(
        "Research quotation viewer: http://%s:%s", args.host, server.server_port
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("Stopping quotation viewer")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
