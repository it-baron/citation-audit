"""REQ-015: Each hosted file operation erases its owned processing workspace."""

import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from docx import Document

from citation_audit.hosted_lifecycle import NAMESPACE, sweep_abandoned, workspace
from citation_audit.hosted_process import ProcessLimits, run_bounded
from tests import test_hosted_server as transport


class AtomicHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = transport.HostedHTTPTests()
        await self.fixture.asyncSetUp()

    async def asyncTearDown(self):
        await self.fixture.asyncTearDown()

    async def test_pdf_page_selectors_work_through_http_and_mcp_and_erase_sources(self):
        # REQ-015: Physical PDF page selectors retain literal matching and cleanup.
        text = "Evidence is checked."
        stream = f"BT /F1 12 Tf 50 750 Td ({text}) Tj ET".encode()
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        ]
        pdf = b"%PDF-1.4\n"
        offsets = []
        for index, value in enumerate(objects, 1):
            offsets.append(len(pdf))
            pdf += f"{index} 0 obj\n".encode() + value + b"\nendobj\n"
        start = len(pdf)
        pdf += b"xref\n0 6\n0000000000 65535 f \n"
        pdf += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
        pdf += f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()
        upload = {
            "filename": "source.pdf",
            "content_base64": base64.b64encode(pdf).decode(),
        }
        for name in ("get_quote", "get_quote_context"):
            for protocol in ("http", "mcp"):
                operation = {
                    "name": name,
                    "arguments": {"quote_text": text, "pdf_page": 1},
                }
                if protocol == "http":
                    async with self.fixture.client.post(
                        self.fixture.url + "/api/process",
                        headers={"X-Api-Key": "dwg_account_a"},
                        json={"upload": upload, "operation": operation},
                    ) as response:
                        self.assertEqual(response.status, 200)
                        payload = await response.json()
                else:
                    code, response = await self.fixture.call(
                        "upload_document", {**upload, "operation": operation}
                    )
                    self.assertEqual(code, 200)
                    self.assertNotIn("error", response)
                    payload = response["result"]["structuredContent"]
                result = payload["result"]
                passage = result if name == "get_quote" else result["selected"]
                self.assertEqual(passage["text"], text)
                self.assertEqual(passage["pdf_page"], 1)
                self.assertEqual(payload["retention"], "deleted_after_result")
                self.assert_clean()
            async with self.fixture.client.post(
                self.fixture.url + "/api/process",
                headers={"X-Api-Key": "dwg_account_a"},
                json={
                    "upload": upload,
                    "operation": {
                        "name": name,
                        "arguments": {"quote_text": text, "pdf_page": 2},
                    },
                },
            ) as response:
                self.assertEqual(response.status, 400)
            self.assert_clean()

    async def test_docx_body_works_through_http_and_mcp_before_erasure(self):
        # REQ-015: Real OOXML and independent python-docx parsing fit hosted limits.
        document = Document()
        document.add_paragraph("Evidence is checked.")
        buffer = io.BytesIO()
        document.save(buffer)
        upload = {
            "filename": "source.docx",
            "content_base64": base64.b64encode(buffer.getvalue()).decode(),
        }
        for protocol in ("http", "mcp"):
            if protocol == "http":
                async with self.fixture.client.post(
                    self.fixture.url + "/api/process",
                    headers={"X-Api-Key": "dwg_account_a"},
                    json={"upload": upload},
                ) as response:
                    self.assertEqual(response.status, 200)
                    payload = await response.json()
            else:
                code, response = await self.fixture.call("upload_document", upload)
                self.assertEqual(code, 200)
                self.assertNotIn("error", response)
                payload = response["result"]["structuredContent"]
            self.assertEqual(
                payload["result"]["contents"]["records"][0]["text"],
                "Evidence is checked.",
            )
            self.assertEqual(payload["retention"], "deleted_after_result")
            self.assert_clean()

    async def test_mcp_upload_returns_result_after_erasure(self):
        # REQ-015: upload_document cannot retain a newly uploaded source.
        _, response = await self.fixture.call(
            "upload_document",
            {
                "filename": "source.txt",
                "content_base64": base64.b64encode(b"Evidence is checked.").decode(),
            },
        )
        payload = response["result"]["structuredContent"]
        self.assertEqual(
            str(uuid.UUID(payload["processing_id"])), payload["processing_id"]
        )
        self.assertEqual(payload["retention"], "deleted_after_result")
        self.assertEqual(
            payload["result"]["contents"]["records"][0]["text"], "Evidence is checked."
        )
        self.assertFalse(list(Path(self.fixture.tmp.name).rglob("*.sqlite")))
        self.assertFalse(list(Path(self.fixture.tmp.name).rglob("original.*")))

    async def test_mcp_upload_can_run_each_research_operation_before_erasure(self):
        # REQ-015: Remote MCP agents can research a file without retaining its IDs.
        for name, arguments in (
            ("get_document", {}),
            ("list_documents", {}),
            ("get_bibliography", {}),
            ("search_quotes", {"query": "Evidence"}),
            ("verify_quote", {"text": "Evidence is checked."}),
            ("get_quote", {"quote_text": "Evidence is checked."}),
            ("get_quote_context", {"quote_text": "Evidence is checked."}),
        ):
            code, response = await self.fixture.call(
                "upload_document",
                {
                    "filename": "source.txt",
                    "content_base64": base64.b64encode(
                        b"Evidence is checked."
                    ).decode(),
                    "operation": {"name": name, "arguments": arguments},
                },
            )
            self.assertEqual(code, 200)
            self.assertNotIn("error", response, name)
            payload = response["result"]["structuredContent"]
            self.assertEqual(payload["retention"], "deleted_after_result")
            self.assertIsInstance(payload["result"], dict)
            if name == "verify_quote":
                self.assertEqual(payload["result"]["verdict"], "exact_match")
            self.assert_clean()

    async def test_mcp_upload_rejects_malformed_atomic_operation(self):
        # REQ-015: Nested operation validation cannot admit arbitrary paths or tools.
        for operation in (
            None,
            {},
            {"name": "audit_document", "arguments": {}},
            {"name": "get_document", "arguments": []},
            {"name": "get_quote", "arguments": {"id": "previous"}},
        ):
            code, response = await self.fixture.call(
                "upload_document",
                {
                    "filename": "source.txt",
                    "content_base64": "RXZpZGVuY2Uu",
                    "operation": operation,
                },
            )
            self.assertEqual(code, 200)
            self.assertEqual(response["error"]["code"], -32602)

    async def process(
        self,
        name="get_document",
        arguments=None,
        text=b"Evidence is checked.",
        key="dwg_account_a",
    ):
        async with self.fixture.client.post(
            self.fixture.url + "/api/process",
            headers={"X-Api-Key": key},
            json={
                "upload": {
                    "filename": "source.txt",
                    "content_base64": base64.b64encode(text).decode(),
                },
                "operation": {"name": name, "arguments": arguments or {}},
            },
        ) as response:
            return response.status, await response.json()

    def assert_clean(self):
        self.assertEqual(list((Path(self.fixture.tmp.name) / NAMESPACE).iterdir()), [])

    async def test_identical_uploads_have_fresh_document_quote_ids_and_no_retrieval(
        self,
    ):
        # REQ-015: SHA provenance is stable, but temporary identifiers are never reused.
        _, first = await self.process()
        _, second = await self.process()
        a, b = first["result"], second["result"]
        self.assertNotEqual(first["processing_id"], second["processing_id"])
        self.assertNotEqual(a["id"], b["id"])
        self.assertNotEqual(
            a["contents"]["records"][0]["id"], b["contents"]["records"][0]["id"]
        )
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertNotIn("path", a)
        for key in ("dwg_account_a", "dwg_account_b"):
            for name, args in (
                ("get_document", {"id": a["id"]}),
                ("get_quote", {"id": a["contents"]["records"][0]["id"]}),
            ):
                _, missing = await self.fixture.call(name, args, key=key)
                self.assertTrue(missing["result"]["isError"])
            async with self.fixture.client.get(
                self.fixture.url + "/files/" + a["id"], headers={"X-Api-Key": key}
            ) as response:
                self.assertEqual(response.status, 404)
        self.assert_clean()

    async def test_all_research_operations_use_current_file_and_context_has_no_dead_link(
        self,
    ):
        # REQ-015: Atomic processing retains every existing research operation.
        cases = (
            ("list_documents", {}),
            ("get_bibliography", {}),
            ("search_quotes", {"query": "Evidence"}),
            ("verify_quote", {"text": "Evidence is checked."}),
            ("get_quote", {"quote_text": "Evidence is checked."}),
            (
                "get_quote_context",
                {"quote_text": "Evidence is checked.", "surrounding": 0},
            ),
        )
        for name, arguments in cases:
            code, response = await self.process(name, arguments)
            self.assertEqual(code, 200, (name, response))
            self.assertEqual(response["retention"], "deleted_after_result")
            serialized = json.dumps(response)
            self.assertNotIn('"file_url"', serialized)
            self.assertNotIn('"source_path"', serialized)
            self.assertNotIn("/files/", serialized)
            self.assertNotIn(self.fixture.tmp.name, serialized)
            if name in ("get_quote", "get_quote_context"):
                result = response["result"]
                passage = result if name == "get_quote" else result["selected"]
                self.assertEqual(passage["text"], "Evidence is checked.")
            if name == "verify_quote":
                self.assertEqual(response["result"]["verdict"], "exact_match")
            self.assert_clean()

    async def test_invalid_stale_and_ambiguous_selectors_fail_after_cleanup(self):
        # REQ-015: No old account/document IDs are reinterpreted as current ownership.
        for name, args, text in (
            ("get_document", {"id": "ref-upload-stale"}, b"Evidence is checked."),
            (
                "verify_quote",
                {"source": "foreign", "text": "Evidence"},
                b"Evidence is checked.",
            ),
            ("get_quote", {"quote_text": "missing"}, b"Evidence is checked."),
            (
                "get_quote_context",
                {"quote_text": "Repeated."},
                b"Repeated.\n\nRepeated.",
            ),
            (
                "get_quote",
                {"quote_text": "Evidence", "id": "old-id"},
                b"Evidence is checked.",
            ),
        ):
            code, _ = await self.process(name, args, text)
            self.assertEqual(code, 400, name)
            self.assert_clean()

    async def test_auth_and_legacy_storage_are_preserved(self):
        # REQ-015: Cleanup touches only new owned workspaces, never a prior library.
        sentinel = Path(self.fixture.tmp.name) / "existing-library"
        sentinel.mkdir()
        source = sentinel / "original.pdf"
        source.write_bytes(b"legacy source bytes")
        code, _ = await self.process(key="invalid")
        self.assertEqual(code, 401)
        code, _ = await self.process()
        self.assertEqual(code, 200)
        self.assertEqual(source.read_bytes(), b"legacy source bytes")
        self.assert_clean()

    async def test_client_abort_reaps_worker_before_erasure_and_allows_recovery(self):
        # REQ-015: Real HTTP disconnect cancels a real child and then deletes its workspace.
        marker = Path(self.fixture.tmp.name) / "owned-worker-pid"

        async def slow_worker(storage, account, operation, arguments, **options):
            program = "import os,sys,time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(20)"
            return await run_bounded(
                program, (str(marker),), b"", ProcessLimits(seconds=25), **options
            )

        with patch("citation_audit.hosted_lifecycle.run_operation", slow_worker):
            task = asyncio.create_task(self.process())
            try:
                async with asyncio.timeout(5):
                    while not marker.exists():
                        await asyncio.sleep(0.02)
                pid = int(marker.read_text())
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                async with asyncio.timeout(5):
                    while list((Path(self.fixture.tmp.name) / NAMESPACE).iterdir()):
                        await asyncio.sleep(0.02)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual((await self.process())[0], 200)
        self.assert_clean()

    async def test_worker_timeout_deletes_all_temporary_bytes(self):
        # REQ-015: A total worker deadline cannot leave its input or indexes behind.
        async def timeout_worker(storage, account, operation, arguments, **options):
            program = "import os,time; from pathlib import Path; Path(os.environ['TMPDIR'],'partial').write_text('input'); time.sleep(10)"
            return await run_bounded(
                program, (), b"", ProcessLimits(seconds=0.2), **options
            )

        with patch("citation_audit.hosted_lifecycle.run_operation", timeout_worker):
            code, result = await self.process()
        self.assertEqual(code, 400)
        self.assertEqual(result["error"], "invalid_request")
        self.assert_clean()


class WorkspaceTests(unittest.TestCase):
    def test_normal_and_exception_cleanup_including_extraction_temporary_files(self):
        # REQ-015: All original, index and extraction-temp bytes share the owned root.
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                with workspace(storage) as current:
                    (current.path / "tmp" / "partial-source").write_bytes(b"partial")
                    self.assertEqual(sweep_abandoned(storage), 0)
                    raise RuntimeError("synthetic failure")
            self.assertEqual(list((storage / NAMESPACE).iterdir()), [])

    def test_crash_sweep_removes_owned_unlocked_workspaces_only(self):
        # REQ-015: Abrupt worker death is recovered without touching legacy or symlinks.
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp)
            program = "from pathlib import Path; import os,sys; from citation_audit.hosted_lifecycle import workspace;\nwith workspace(Path(sys.argv[1])) as w:\n (w.path/'tmp'/'partial').write_text('crash'); os._exit(7)"
            result = subprocess.run(
                [sys.executable, "-c", program, tmp], timeout=10, capture_output=True
            )
            self.assertEqual(result.returncode, 7)
            legacy = storage / "legacy"
            legacy.mkdir()
            (legacy / "keep").write_text("existing")
            link = storage / NAMESPACE / ("a" * 32)
            link.symlink_to(legacy, target_is_directory=True)
            self.assertEqual(sweep_abandoned(storage), 1)
            self.assertEqual((legacy / "keep").read_text(), "existing")
            self.assertTrue(link.is_symlink())

    def test_root_symlink_is_rejected(self):
        # REQ-015: Configured processing namespace cannot redirect deletion elsewhere.
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp)
            target = storage / "legacy"
            target.mkdir()
            (storage / NAMESPACE).symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                with workspace(storage):
                    self.fail("Unsafe namespace admitted")

    def test_completed_workspace_accepts_concurrent_janitor_cleanup(self):
        # REQ-015: The sweeper can win after lease release without failing a result.
        from citation_audit import hosted_lifecycle

        original = hosted_lifecycle.remove_unlocked

        def finish_after_sweep(path):
            self.assertTrue(original(path))
            return original(path)

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(hosted_lifecycle, "remove_unlocked", finish_after_sweep):
                with workspace(Path(tmp)) as current:
                    (current.path / "tmp" / "partial").write_text("temporary")
            self.assertEqual(list((Path(tmp) / NAMESPACE).iterdir()), [])

    def test_inherited_worker_lease_prevents_cleanup_until_reaped(self):
        # REQ-015: A live child keeps crash recovery from deleting its workspace.
        with tempfile.TemporaryDirectory() as tmp:
            child = None
            try:
                with self.assertRaisesRegex(RuntimeError, "cleanup lease"):
                    with workspace(Path(tmp)) as current:
                        child = subprocess.Popen(
                            [sys.executable, "-c", "import time; time.sleep(30)"],
                            pass_fds=(current.descriptor,),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                self.assertEqual(sweep_abandoned(Path(tmp)), 0)
                self.assertTrue(current.path.exists())
            finally:
                if child is not None:
                    child.kill()
                    child.wait(timeout=5)
            self.assertEqual(sweep_abandoned(Path(tmp)), 1)
            self.assertFalse(current.path.exists())
