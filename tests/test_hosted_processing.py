"""REQ-015: Each hosted file operation erases its owned processing workspace."""

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from citation_audit.hosted_lifecycle import NAMESPACE, sweep_abandoned, workspace
from citation_audit.hosted_process import ProcessLimits, run_bounded
from tests import test_hosted_server as transport


class AtomicHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = transport.HostedHTTPTests()
        await self.fixture.asyncSetUp()

    async def asyncTearDown(self):
        await self.fixture.asyncTearDown()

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
