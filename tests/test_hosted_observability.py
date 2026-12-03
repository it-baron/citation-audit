"""REQ-009/REQ-012: Safe diagnostics and bounded cleanup across real workers."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from citation_audit.hosted_process import ProcessLimits, run_bounded, run_operation
from tests.e2e.harness import command


class HostedObservabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_worker_preserves_safe_error_class_and_phase_only(self):
        # REQ-009: The cause is inspectable internally without exposing input or paths.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            storage_file = root / "private-storage-sentinel"
            storage_file.write_text("synthetic")
            cases = (
                (
                    root / "library",
                    "upload_document",
                    {"filename": "../sensitive-sentinel.pdf", "content_base64": "eA=="},
                    "ValueError",
                ),
                (storage_file, "list_documents", {}, "FileExistsError"),
            )
            for storage, operation, arguments, expected in cases:
                with self.subTest(error_class=expected):
                    with self.assertLogs(
                        "citation_audit.hosted_process", "WARNING"
                    ) as logs:
                        with self.assertRaisesRegex(
                            ValueError,
                            "Document could not be processed within hosted limits",
                        ):
                            await asyncio.wait_for(
                                run_operation(
                                    storage, "synthetic-account", operation, arguments
                                ),
                                5,
                            )
                    rendered = "\n".join(logs.output)
                    self.assertIn("class=" + expected, rendered)
                    self.assertIn("phase=tool_execution", rendered)
                    for private in (
                        temporary,
                        "sensitive-sentinel",
                        "private-storage-sentinel",
                        "synthetic-account",
                    ):
                        self.assertNotIn(private, rendered)

    async def test_untrusted_diagnostic_values_cannot_be_logged(self):
        # REQ-009: A malformed subprocess envelope cannot inject arbitrary log text.
        response = json.dumps(
            {
                "error": "processing_failed",
                "error_class": "secret-token",
                "error_phase": "/private/source",
            }
        ).encode()
        with patch(
            "citation_audit.hosted_process.run_bounded",
            new=AsyncMock(return_value=response),
        ):
            with self.assertLogs("citation_audit.hosted_process", "WARNING") as logs:
                with self.assertRaisesRegex(
                    ValueError, "Document could not be processed"
                ):
                    await run_operation(
                        Path("unused"), "synthetic", "list_documents", {}
                    )
        self.assertIn("class=UnknownError phase=unknown", "\n".join(logs.output))
        self.assertNotIn("secret-token", "\n".join(logs.output))
        self.assertNotIn("/private/source", "\n".join(logs.output))

    async def test_parent_logs_failures_before_or_after_worker_envelope(self):
        # REQ-009: Import/serialization failures are visible even without a child envelope.
        cases = (
            (
                "raise RuntimeError('private-token-sentinel')",
                "ValueError",
                "worker_process",
            ),
            ("print('private-token-sentinel')", "JSONDecodeError", "worker_response"),
            ("print('[]')", "ValueError", "worker_response"),
            ("print('{}')", "ValueError", "worker_response"),
        )
        for program, expected, phase in cases:

            async def run_actual(*args, **kwargs):
                return await run_bounded(program, (), b"", ProcessLimits(seconds=1))

            with self.subTest(phase=phase, program=program):
                with patch(
                    "citation_audit.hosted_process.run_bounded", side_effect=run_actual
                ):
                    with self.assertLogs(
                        "citation_audit.hosted_process", "WARNING"
                    ) as logs:
                        with self.assertRaises(ValueError):
                            await asyncio.wait_for(
                                run_operation(
                                    Path("unused"), "synthetic", "list_documents", {}
                                ),
                                3,
                            )
                rendered = "\n".join(logs.output)
                self.assertIn(f"class={expected} phase={phase}", rendered)
                self.assertNotIn("private-token-sentinel", rendered)

    async def test_full_worker_pipes_preserve_output_error_without_hanging(self):
        # REQ-012: Outer process deadline makes the ORIGINAL implementation fail safely.
        root = Path(__file__).resolve().parents[1]
        for channel, own_group in (
            ("stdout", True),
            ("stderr", True),
            ("stdout", False),
            ("stderr", False),
        ):
            with self.subTest(channel=channel, own_group=own_group):
                child_code = f"import sys; sys.{channel}.buffer.write(b'x'*10000000)"
                program = (
                    "import asyncio\n"
                    "from citation_audit.hosted_process import ProcessLimits,run_bounded\n"
                    "async def main():\n"
                    " try:\n"
                    f"  await run_bounded({child_code!r},(),b'',ProcessLimits(stdout_bytes=1024,stderr_bytes=1024,seconds=1),own_group={own_group!r})\n"
                    " except ValueError as error:\n"
                    "  assert 'output limit' in str(error),str(error)\n"
                    "  print('bounded_output')\n"
                    " else:\n"
                    "  raise AssertionError('no output-limit failure')\n"
                    "asyncio.run(main())\n"
                )
                result = await command(
                    [sys.executable, "-c", program], cwd=root, timeout=5
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertEqual(result.stdout.strip(), b"bounded_output")
                self.assertNotIn(b"Exception ignored", result.stderr)

    async def test_cancelled_worker_finishes_and_next_worker_succeeds(self):
        # REQ-012: Cancellation retains its type, cleans up and does not retain capacity.
        running = asyncio.create_task(
            run_bounded(
                "import time; time.sleep(120)", (), b"", ProcessLimits(seconds=125)
            )
        )
        await asyncio.sleep(0.1)
        running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(running, 3)
        self.assertEqual(
            await asyncio.wait_for(
                run_bounded("print('recovered')", (), b"", ProcessLimits(seconds=1)), 3
            ),
            b"recovered\n",
        )
