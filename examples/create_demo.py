"""Generate synthetic sources and manuscripts; contains no real research text."""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document

SOURCE_TEXT = (
    "Shared checking routines make the evidence available to every participant."
)


def make_pdf(text: str) -> bytes:
    """Produce one deterministic text-only PDF for the self-contained demo."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 11 Tf 40 750 Td ({escaped}) Tj ET\n".encode("ascii")
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"endstream",
    )
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(output)


def create_demo(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    outputs = [directory / name for name in ("source.pdf", "good.docx", "bad.docx")]
    if any(path.exists() for path in outputs):
        raise ValueError("Demo output already exists; choose an empty directory")
    outputs[0].write_bytes(make_pdf(SOURCE_TEXT))
    for name, text, page in (
        ("good.docx", SOURCE_TEXT, 1),
        ("bad.docx", SOURCE_TEXT.replace("make", "do not make"), 9),
    ):
        doc = Document()
        doc.add_heading("Synthetic audit example", level=1)
        doc.add_paragraph('"' + text + '" [1, PDF p. ' + str(page) + "].")
        doc.add_heading("References", level=1)
        doc.add_paragraph(
            "[1] Example Researcher. A synthetic study of shared checks. 2026. https://doi.org/10.1234/citation-audit-demo"
        )
        doc.save(directory / name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    create_demo(parser.parse_args().directory)


if __name__ == "__main__":
    main()
