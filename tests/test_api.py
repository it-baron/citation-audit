"""API and staging ingestion checks with real HTTP, files and SQLite."""

import hashlib
import http.client
import json

from tests import test_viewer as fixtures


class ApiTests(fixtures.ViewerTests):
    def test_api_quote_preserves_text_and_locator(self):
        # REQ-001: Structured quotation data retains exact registered text.
        status, _, body = self.request("/api/quotes/q-first")
        self.assertEqual(status, 200)
        row = json.loads(body)
        self.assertEqual(row["text"], "exact verification <script>alert(1)</script>")
        self.assertEqual(row["pdf_page"], 2)
        self.assertEqual(row["source_id"], "ref-file-source")
        self.assertEqual(row["pdf_url"], "/files/ref-file-source")
        self.assertEqual(self.request("/openapi.json")[0], 200)

    def test_upload_indexes_and_deduplicates_without_registry_writes(self):
        # REQ-001: Uploads are append-only and never enter verified registries.
        from citation_audit.api import ResearchAPI

        api = ResearchAPI(self.store)
        before = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        source = self.root / "incoming.txt"
        source.write_text(
            "Unique uploaded verification evidence.\n\nAnother exact paragraph.",
            encoding="utf-8",
        )
        result = api.index_document(str(source), title="Uploaded research")
        self.assertFalse(result["duplicate"])
        self.assertEqual(result["verification"], "machine_extracted")
        duplicate = api.index_document(str(source))
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(result["document_id"], duplicate["document_id"])
        matches = api.search("Unique uploaded", result["document_id"])
        self.assertEqual(matches["total"], 1)
        quote = api.quote(matches["records"][0]["id"])
        self.assertEqual(quote["text"], "Unique uploaded verification evidence.")
        self.assertEqual(quote["verification"], "machine_extracted")
        after = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.data.glob("*.sqlite")
        }
        self.assertEqual(before, after)

    def test_upload_rejects_bad_pdf_and_cross_origin_write(self):
        # REQ-001: A mislabeled or unextractable upload is not indexed.
        from citation_audit.api import ResearchAPI

        api = ResearchAPI(self.store)
        bad = self.root / "bad.pdf"
        bad.write_bytes(b"not a PDF")
        with self.assertRaises(ValueError):
            api.index_document(str(bad))
        self.assertEqual(
            self.request("/api/documents", {"Origin": "https://other.example"}, "POST")[
                0
            ],
            403,
        )

    def test_real_pdf_multipart_page_bbox_and_scanned_rejection(self):
        # REQ-001: Drive real PDF upload, extraction, search and duplicate flow.
        def make_pdf(text):
            stream = ("BT /F1 14 Tf 50 750 Td (" + text + ") Tj ET").encode()
            objects = [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
                b"<< /Length "
                + str(len(stream)).encode()
                + b" >>\nstream\n"
                + stream
                + b"\nendstream",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            ]
            data, offsets = b"%PDF-1.4\n", [0]
            for index, obj in enumerate(objects, 1):
                offsets.append(len(data))
                data += str(index).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
            xref = len(data)
            data += b"xref\n0 6\n0000000000 65535 f \n"
            data += b"".join(
                f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:]
            )
            return (
                data
                + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
                + str(xref).encode()
                + b"\n%%EOF\n"
            )

        def post(data):
            boundary = "research-upload-test-boundary"
            body = (
                (
                    "--"
                    + boundary
                    + '\r\nContent-Disposition: form-data; name="file"; filename="research.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
                ).encode()
                + data
                + ("\r\n--" + boundary + "--\r\n").encode()
            )
            client = http.client.HTTPConnection(
                "127.0.0.1", self.server.server_port, timeout=30
            )
            client.request(
                "POST",
                "/api/documents",
                body=body,
                headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
            )
            response = client.getresponse()
            result = response.status, json.loads(response.read())
            client.close()
            return result

        pdf = make_pdf("Uploaded PDF verification specimen")
        status, result = post(pdf)
        self.assertEqual(status, 201)
        identifier = result["document_id"]
        self.assertEqual(result["verification"], "machine_extracted")
        status, _, body = self.request("/api/search?q=specimen&source=" + identifier)
        self.assertEqual(status, 200)
        found = json.loads(body)["records"][0]
        self.assertEqual(found["text"], "Uploaded PDF verification specimen")
        self.assertEqual(found["pdf_page"], 1)
        self.assertEqual(len(found["bbox"]), 4)
        self.assertEqual(self.request(found["pdf_url"])[2], pdf)
        status, repeated = post(pdf)
        self.assertEqual(status, 200)
        self.assertTrue(repeated["duplicate"])
        status, empty = post(make_pdf(""))
        self.assertEqual(status, 422)
        self.assertIn("OCR", empty["error"])


if __name__ == "__main__":
    import unittest

    unittest.main()
