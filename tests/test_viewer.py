"""Integration tests use real temporary SQLite databases and HTTP requests."""

import hashlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from citation_audit.app import ViewerServer
from citation_audit.store import Store, literal_query
from citation_audit.views import external


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        self.data.mkdir(parents=True)
        (self.root / "paper.pdf").write_bytes(b"%PDF-1.4 source")
        for kind in ("quotes", "references", "publications"):
            with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
                db.execute(
                    "CREATE TABLE records(id TEXT PRIMARY KEY,title TEXT,text TEXT,meta TEXT,payload TEXT,created_at TEXT,supersedes TEXT)"
                )
                db.execute(
                    "CREATE VIRTUAL TABLE records_fts USING fts5(title,text,meta,content='records',content_rowid='rowid')"
                )
        self.add("references", "ref-file-source", "Source", "Citation", (), "paper.pdf")
        self.add(
            "references", "ref-file-outside", "Outside", "Outside", (), "../outside.pdf"
        )
        self.add(
            "publications",
            "pub-source",
            "Paper title",
            "Full bibliography",
            ("ref-file-source",),
        )
        self.add(
            "quotes",
            "q-old",
            "Paper title",
            "obsolete verification",
            ("ref-file-source",),
            "paper.pdf",
            1,
            1,
        )
        self.add(
            "quotes",
            "q-first",
            "Paper title",
            "exact verification <script>alert(1)</script>",
            ("ref-file-source",),
            "paper.pdf",
            2,
            1,
            "q-old",
        )
        self.add(
            "quotes",
            "q-second",
            "Paper title",
            "second verification paragraph",
            ("ref-file-source",),
            "paper.pdf",
            2,
            2,
        )
        self.add(
            "quotes",
            "q-other",
            "Another paper",
            "verification elsewhere",
            ("ref-file-other",),
            "",
            1,
            1,
        )
        self.add(
            "quotes",
            "q-meta",
            "Unrelated",
            "No matching term",
            ("ref-file-source",),
            "paper.pdf",
            3,
            1,
            meta="verification",
        )
        self.store = Store(self.root)
        self.server = ViewerServer(("127.0.0.1", 0), self.store)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def add(
        self,
        kind,
        identifier,
        title,
        text,
        sources=(),
        path="",
        page=0,
        block=0,
        supersedes="",
        meta="",
        image="",
    ):
        payload = {
            "id": identifier,
            "title": title,
            "text": text,
            "sources": sources,
            "status": "verified",
            "supersedes": supersedes,
            "locator": f"PDF page {page}; block {block}",
            "language": "en",
            "attributes": {
                "repository_path": path,
                "pdf_page": page,
                "sha256": "sha",
                "full_citation": "Full bibliography",
                "canonical_url": "https://example.test/paper",
                "asset_path": image,
                "caption": "Figure caption" if image else "",
            },
        }
        with closing(sqlite3.connect(self.data / (kind + ".sqlite"))) as db, db:
            cursor = db.execute(
                "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
                (
                    identifier,
                    title,
                    text,
                    meta,
                    json.dumps(payload),
                    "2026-12-03",
                    supersedes,
                ),
            )
            db.execute(
                "INSERT INTO records_fts(rowid,title,text,meta) VALUES(?,?,?,?)",
                (cursor.lastrowid, title, text, meta),
            )

    def request(self, path, headers=None, method="GET"):
        client = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=5
        )
        client.request(method, path, headers=headers or {})
        response = client.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        client.close()
        return result

    def test_literal_search_filters_versions_sources_and_metadata(self):
        # REQ-001: FTS ranking searches content and keeps exact source scope.
        self.assertEqual(
            literal_query('"bounded rationality" OR (bad*)'),
            '"bounded rationality" AND "OR" AND "bad"',
        )
        result = self.store.search("verification", "ref-file-source")
        self.assertEqual({r.id for r in result.records}, {"q-first", "q-second"})
        self.assertEqual(result.total, 2)
        self.assertEqual(self.store.search("zzzznone").total, 0)
        self.assertEqual(self.store.search('" OR 1=1 --').total, 0)

    def test_document_contents_are_ordered_and_page_scoped(self):
        # REQ-001: Reading order and exact text survive the rendering boundary.
        result = self.store.search("", "ref-file-source", pdf_page=2)
        self.assertEqual([r.id for r in result.records], ["q-first", "q-second"])
        self.assertEqual(
            self.store.document_pages("ref-file-source", self.store.version()), (2, 3)
        )
        status, _, body = self.request("/quotes/q-first")
        self.assertEqual(status, 200)
        self.assertIn(b"&lt;script&gt;", body)
        self.assertNotIn(b"<script>alert", body)
        self.assertIn(b"/files/ref-file-source#page=2", body)
        self.assertIn(b"Full bibliography", body)

    def test_http_and_htmx_search_bibliography_and_history_fallback(self):
        # REQ-001: GET works without JS and history restore gets a full document.
        status, _, body = self.request("/?q=verification")
        self.assertEqual(status, 200)
        self.assertIn(b"<!doctype html>", body)
        self.assertIn(b'hx-get="/"', body)
        status, _, partial = self.request("/?q=verification", {"HX-Request": "true"})
        self.assertEqual(status, 200)
        self.assertIn(b'<main id="main">', partial)
        self.assertNotIn(b"<!doctype html>", partial)
        _, _, restored = self.request(
            "/?q=verification",
            {"HX-Request": "true", "HX-History-Restore-Request": "true"},
        )
        self.assertIn(b"<!doctype html>", restored)
        for path in (
            "/bibliography",
            "/documents",
            "/documents/ref-file-source?pdf_page=2",
        ):
            self.assertEqual(self.request(path)[0], 200)
        self.assertEqual(self.request("/?page=-1")[0], 400)

    def test_file_allowlist_read_only_and_range(self):
        # REQ-001 and REQ-001: Registered files only, no registry mutation.
        before = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        status, headers, body = self.request(
            "/files/ref-file-source", {"Range": "bytes=0-4"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(body, b"%PDF-")
        self.assertEqual(self.request("/files/ref-file-outside")[0], 404)
        self.assertEqual(self.request("/files/..%2F..%2Fetc%2Fpasswd")[0], 404)
        self.assertEqual(self.request("/", method="POST")[0], 405)
        with closing(self.store.connect("quotes")) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM records")
        after = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        self.assertEqual(before, after)
        self.assertEqual(external("javascript:alert(1)"), "")

    def test_image_description_is_not_presented_as_verbatim_quote(self):
        # REQ-001 and REQ-001: Preserve image/description distinction.
        image_bytes = b"\x89PNG\r\n\x1a\n"
        (self.root / "figure.png").write_bytes(image_bytes)
        self.add(
            "references",
            "ref-image-figure",
            "Figure",
            "Description",
            image="figure.png",
        )
        self.add(
            "quotes",
            "quote-image-example",
            "Figure",
            "Search description",
            ("ref-file-source", "ref-image-figure"),
            "paper.pdf",
            2,
            1,
            image="figure.png",
        )
        status, _, body = self.request("/quotes/quote-image-example")
        self.assertEqual(status, 200)
        self.assertIn(b'<img class="registry-image', body)
        self.assertNotIn(b"<blockquote", body)
        self.assertIn(b"Searchable description", body)
        self.assertEqual(self.request("/files/ref-image-figure")[2], image_bytes)


if __name__ == "__main__":
    unittest.main()
