"""Read-only document adapters; exact extracted text and independent checks."""

from __future__ import annotations

import asyncio
import re
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from zipfile import ZipFile

import pypdfium2 as pdfium
from docx import Document
from openpyxl import load_workbook


@dataclass(frozen=True)
class Fragment:
    text: str
    locator: str
    index: int
    method: str
    page: int = 0
    start: int = 0
    end: int = 0
    bbox: tuple[float, ...] = ()
    author: str = ""
    date: str = ""


@dataclass(frozen=True)
class PageCheck:
    page: int
    characters: int
    agreement: float
    independent_characters: int
    unmatched: str = ""
    low_text: bool = False
    outside_blocks: tuple[int, ...] = ()
    sequence_failures: tuple[int, ...] = ()
    checked_lines: int = 0


@dataclass(frozen=True)
class Extraction:
    fragments: tuple[Fragment, ...]
    pages: int = 0
    checks: tuple[PageCheck, ...] = ()
    notes: tuple[str, ...] = ()


def comparison_text(value: str) -> str:
    """Normalize only for engine comparison; never alter stored quotation text."""
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", value)
        if unicodedata.category(c) in {"Lu", "Ll", "Lt", "Lo", "Nd", "Nl", "No"}
    )


async def run_tool(arguments: list[str], timeout: int = 120) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *arguments, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        await process.communicate()
        raise RuntimeError(f"Timed out after {timeout}s: {arguments[0]}") from None
    if process.returncode:
        raise RuntimeError(f"{arguments[0]} failed: {stderr.decode(errors='replace')}")
    return stdout


def _pdfium_pages(path: Path) -> tuple[str, ...]:
    with pdfium.PdfDocument(str(path)) as document:
        output = []
        for page in document:
            text = page.get_textpage()
            output.append(text.get_text_bounded())
            text.close()
            page.close()
        return tuple(output)


async def extract_pdf(path: Path) -> Extraction:
    xml = await run_tool(["pdftotext", "-bbox-layout", "-enc", "UTF-8", str(path), "-"])
    # Some PDFs expose control glyphs forbidden in XML 1.0. Escape for parsing
    # and restore them in the quoted text; do not silently discard source text.
    decoded = xml.decode("utf-8")
    controls = {
        chr(i): f"__PDF_CONTROL_{i:02X}__" for i in range(32) if i not in (9, 10, 13)
    }
    for character, token in controls.items():
        if token in decoded:
            raise ValueError(f"XML control escape collision: {path}")
        decoded = decoded.replace(character, token)
    root = ET.fromstring(decoded)
    pages = root.findall(".//{*}page")
    independent = await asyncio.to_thread(_pdfium_pages, path)
    if len(pages) != len(independent):
        raise ValueError(
            f"PDF page count disagrees: {path}: {len(pages)} != {len(independent)}"
        )
    fragments: list[Fragment] = []
    checks = []
    for page_number, (page, checked_text) in enumerate(zip(pages, independent), 1):
        page_text = []
        outside = []
        sequence_failures = []
        checked_lines = 0
        independent_sequence = comparison_text(checked_text)
        for block_number, block in enumerate(page.findall(".//{*}block"), 1):
            lines = [
                " ".join(w.text or "" for w in line.findall("{*}word"))
                for line in block.findall("{*}line")
            ]
            value = "\n".join(lines)
            for character, token in controls.items():
                value = value.replace(token, character)
            if not value.strip():
                continue
            page_text.append(value)
            position = 0
            for line in value.splitlines():
                needle = comparison_text(line)
                if not needle:
                    continue
                checked_lines += 1
                found = independent_sequence.find(needle, position)
                if found < 0:
                    sequence_failures.append(block_number)
                    break
                position = found + len(needle)
            bbox = tuple(
                float(block.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")
            )
            if (
                bbox[0] < -1
                or bbox[1] < -1
                or bbox[2] > float(page.attrib["width"]) + 1
                or bbox[3] > float(page.attrib["height"]) + 1
            ):
                outside.append(block_number)
            fragments.append(
                Fragment(
                    value,
                    f"PDF page {page_number}; block {block_number}",
                    block_number,
                    "poppler-bbox-layout",
                    page_number,
                    bbox=bbox,
                )
            )
        left = Counter(comparison_text("\n".join(page_text)))
        right = Counter(comparison_text(checked_text))
        shared = sum((left & right).values())
        total = max(sum(left.values()), sum(right.values()))
        agreement = shared / total if total else 1.0
        unmatched = (
            f"poppler_only={dict(left-right)}; pdfium_only={dict(right-left)}"
            if left != right
            else ""
        )
        checks.append(
            PageCheck(
                page_number,
                sum(left.values()),
                round(agreement, 8),
                sum(right.values()),
                unmatched,
                total < 40,
                tuple(outside),
                tuple(sequence_failures),
                checked_lines,
            )
        )
    return Extraction(
        tuple(fragments),
        len(pages),
        tuple(checks),
        (
            "Poppler block boundaries; physical PDF pages, not inferred printed pagination.",
        ),
    )


def extract_text(path: Path) -> Extraction:
    raw = path.read_bytes()
    value = raw.decode("utf-8-sig")
    fragments: list[Fragment] = []
    pattern = r"\S[\s\S]*?(?=(?:\r?\n)[ \t]*(?:\r?\n)|\Z)"
    if path.suffix.lower() == ".txt" and not re.search(r"\n[ \t\r]*\n", value):
        pattern = r"[^\r\n]+"
    for index, match in enumerate(re.finditer(pattern, value), 1):
        start, end = match.span()
        first_line = value.count("\n", 0, start) + 1
        last_line = value.count("\n", 0, end) + 1
        fragment = Fragment(
            match.group(),
            f"lines {first_line}-{last_line}; characters {start}-{end}; paragraph {index}",
            index,
            "exact-source-character-slice",
            start=start,
            end=end,
        )
        if value[start:end] != fragment.text:
            raise ValueError(f"Source slice verification failed: {path}")
        fragments.append(fragment)
    return Extraction(tuple(fragments))


WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _word_paragraph(element: ET.Element) -> str:
    output = []
    for child in element:
        if child.tag in {WORD + "pPr", WORD + "rPr", WORD + "sectPr"}:
            continue
        if child.tag == WORD + "t":
            output.append(child.text or "")
        elif child.tag == WORD + "noBreakHyphen":
            output.append("-")
        elif child.tag == WORD + "tab":
            output.append("\t")
        elif child.tag in {WORD + "br", WORD + "cr"}:
            if child.attrib.get(WORD + "type", "textWrapping") == "textWrapping":
                output.append("\n")
        else:
            output.append(_word_paragraph(child))
    return "".join(output)


def extract_docx(path: Path) -> Extraction:
    fragments: list[Fragment] = []
    with ZipFile(path) as archive:
        parts = sorted(
            n
            for n in archive.namelist()
            if re.fullmatch(
                r"word/(document|comments|footnotes|endnotes|header\d+|footer\d+)\.xml",
                n,
            )
        )
        body_paragraphs = []
        for part in parts:
            root = ET.fromstring(archive.read(part))
            comment_metadata = {
                id(paragraph): (
                    comment.attrib.get(WORD + "author", ""),
                    comment.attrib.get(WORD + "date", ""),
                )
                for comment in root.iter(WORD + "comment")
                for paragraph in comment.iter(WORD + "p")
            }
            for index, element in enumerate(root.iter(WORD + "p"), 1):
                value = _word_paragraph(element)
                if part == "word/document.xml":
                    body_paragraphs.append(value)
                if value.strip():
                    author, date = comment_metadata.get(id(element), ("", ""))
                    fragments.append(
                        Fragment(
                            value,
                            f"{part}; w:p {index}",
                            index,
                            "docx-ooxml-paragraph",
                            author=author,
                            date=date,
                        )
                    )
        document = Document(str(path))
        expected = [p.text for p in document.paragraphs if p.text.strip()]
        # python-docx independently confirms body paragraphs. Tables and notes
        # retain their exact OOXML w:t sequence and part-specific locator.
        if any(value not in body_paragraphs for value in expected):
            raise ValueError(f"DOCX XML and python-docx disagree: {path}")
    return Extraction(
        tuple(fragments),
        notes=(
            "Body XML checked against python-docx; tables, comments, notes and headers retain OOXML locators.",
        ),
    )


def extract_xlsx(path: Path) -> Extraction:
    workbook = load_workbook(path, read_only=False, data_only=False)
    fragments: list[Fragment] = []
    for sheet in workbook:
        for row in sheet:
            for cell in row:
                if cell.value is not None:
                    value = str(cell.value)
                    fragments.append(
                        Fragment(
                            value,
                            f"sheet {sheet.title!r}; cell {cell.coordinate}",
                            len(fragments) + 1,
                            "openpyxl-cell-value",
                        )
                    )
                    if str(sheet[cell.coordinate].value) != value:
                        raise ValueError(
                            f"Spreadsheet cell verification failed: {path}: {cell.coordinate}"
                        )
                if cell.comment:
                    fragments.append(
                        Fragment(
                            cell.comment.text,
                            f"sheet {sheet.title!r}; cell {cell.coordinate}; comment by {cell.comment.author}",
                            len(fragments) + 1,
                            "openpyxl-cell-comment",
                        )
                    )
    workbook.close()
    return Extraction(
        tuple(fragments),
        notes=("Exact cell values/formulas, without inventing pagination.",),
    )


async def extract_legacy_doc(path: Path) -> Extraction:
    raw_text = await run_tool(["textutil", "-convert", "txt", "-stdout", str(path)])
    converted = await run_tool(["textutil", "-convert", "docx", "-stdout", str(path)])
    with tempfile.TemporaryDirectory(prefix="citation-doc-extraction-") as temporary:
        temporary_path = Path(temporary) / "converted.docx"
        temporary_path.write_bytes(converted)
        result = await asyncio.to_thread(extract_docx, temporary_path)
    extracted_text = "\n".join(fragment.text for fragment in result.fragments)
    if comparison_text(raw_text.decode("utf-8")) != comparison_text(extracted_text):
        raise ValueError(f"DOC text and DOCX conversion disagree: {path}")
    fragments = tuple(
        replace(
            fragment,
            locator="textutil converted DOCX; " + fragment.locator,
            method="macos-textutil-doc-to-docx-ooxml",
        )
        for fragment in result.fragments
    )
    return Extraction(
        fragments,
        notes=(
            "Legacy DOC actual paragraphs via DOCX conversion; complete text independently checked against textutil plain-text conversion. No fixed pagination inferred.",
        ),
    )


async def extract(path: Path) -> Extraction:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return await extract_pdf(path)
    if suffix == ".doc":
        return await extract_legacy_doc(path)
    if suffix == ".docx":
        return await asyncio.to_thread(extract_docx, path)
    if suffix == ".xlsx":
        return await asyncio.to_thread(extract_xlsx, path)
    if suffix in {".md", ".txt", ".tex", ".bib", ".ris"}:
        return await asyncio.to_thread(extract_text, path)
    raise ValueError(f"Unsupported extraction format: {path.suffix}")
