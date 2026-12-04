"""REQ-009: Safe resource-limit probes; never expand a document bomb."""

import asyncio
import io
import struct
import unittest
import zipfile


class HostedLimitsTests(unittest.IsolatedAsyncioTestCase):
    async def test_threaded_docx_parsing_fits_the_existing_worker_memory_bound(self):
        # REQ-015: Small valid DOCX files must parse within the unchanged worker limit.
        from citation_audit.hosted_process import ProcessLimits, run_bounded

        program = """
import asyncio, io
from docx import Document
document = Document()
document.add_paragraph('Evidence is checked.')
data = io.BytesIO()
document.save(data)
async def main():
    parsed = await asyncio.to_thread(Document, io.BytesIO(data.getvalue()))
    print(parsed.paragraphs[0].text)
asyncio.run(main())
"""
        result = await run_bounded(program, (), b"", ProcessLimits(seconds=10))
        self.assertEqual(result.strip(), b"Evidence is checked.")

    def test_archive_declared_expansion_rejected_before_extraction(self):
        # REQ-009: Only ZIP metadata is read; the advertised giant entry is never opened.
        from citation_audit.hosted_tools import validate_archive

        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", "<document/>")
        data = bytearray(out.getvalue())
        offset = data.index(b"PK\x01\x02")
        struct.pack_into("<I", data, offset + 24, 545259666)
        with self.assertRaisesRegex(ValueError, "expanded"):
            validate_archive("source.docx", bytes(data))

    async def test_child_output_and_timeout_are_bounded(self):
        # REQ-009: A noisy or blocked child is terminated without retaining its output.
        from citation_audit.hosted_process import ProcessLimits, run_bounded

        limits = ProcessLimits(stdout_bytes=1024, stderr_bytes=1024, seconds=0.5)
        with self.assertRaisesRegex(ValueError, "output"):
            await run_bounded('print("x" * 2048)', (), b"", limits)
        with self.assertRaisesRegex(ValueError, "time"):
            await run_bounded("import time; time.sleep(10)", (), b"", limits)
        await asyncio.sleep(0.05)

    async def test_stderr_and_linux_address_space_are_bounded(self):
        # REQ-009: Enforced virtual-memory denial is checked without a host OOM.
        import sys

        from citation_audit.hosted_process import ProcessLimits, run_bounded

        limits = ProcessLimits(stdout_bytes=1024, stderr_bytes=1024)
        with self.assertRaisesRegex(ValueError, "output"):
            await run_bounded(
                'import sys; sys.stderr.write("x" * 2048)', (), b"", limits
            )
        if sys.platform == "linux":
            result = await run_bounded(
                '\ntry:\n value = bytearray(256 * 1024 * 1024)\nexcept MemoryError:\n print("memory_bound")\n',
                (),
                b"",
                limits,
            )
            self.assertEqual(result.strip(), b"memory_bound")
