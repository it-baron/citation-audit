"""Read DOCX text parts once, preserving stable paragraph locations."""

import hashlib
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass(frozen=True)
class Paragraph:
    index: int
    part: str
    location: str
    text: str
    style: str


@dataclass(frozen=True)
class Document:
    sha256: str
    paragraphs: tuple[Paragraph, ...]
    parts: tuple[str, ...]
    unsupported: tuple[str, ...]


def _text(element: ET.Element) -> str:
    if element.tag == WORD + "t":
        return element.text or ""
    if element.tag in (WORD + "tab",):
        return "\t"
    if element.tag in (WORD + "br", WORD + "cr"):
        return "\n"
    return "".join(_text(child) for child in element if child.tag != WORD + "p")


def _paragraphs(root: ET.Element, part: str, offset: int) -> tuple[Paragraph, ...]:
    result: list[Paragraph] = []

    def walk(node: ET.Element, location: str) -> None:
        if node.tag == WORD + "p":
            style = node.find(WORD + "pPr/" + WORD + "pStyle")
            result.append(
                Paragraph(
                    offset + len(result) + 1,
                    part,
                    location,
                    _text(node),
                    style.get(WORD + "val", "") if style is not None else "",
                )
            )
        counts: dict[str, int] = {}
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            counts[name] = counts.get(name, 0) + 1
            walk(child, location + "/" + name + "[" + str(counts[name]) + "]")

    walk(root, root.tag.rsplit("}", 1)[-1])
    return tuple(result)


def _read_document(path: Path) -> Document:
    if path.suffix.lower() != ".docx":
        raise ValueError("Document auditing accepts DOCX files")
    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("DOCX exceeds 50 MiB")
    content = path.read_bytes()
    paragraphs: list[Paragraph] = []
    unsupported: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if "word/document.xml" not in names:
            raise ValueError("DOCX has no word/document.xml")
        parts = ("word/document.xml",) + tuple(
            sorted(
                name
                for name in names
                if re.fullmatch(
                    r"word/(?:footnotes|endnotes|header\d+|footer\d+)\.xml", name
                )
            )
        )
        if sum(archive.getinfo(name).file_size for name in parts) > 20 * 1024 * 1024:
            raise ValueError("Expanded DOCX text exceeds 20 MiB")
        for part in parts:
            root = ET.fromstring(archive.read(part))
            paragraphs.extend(_paragraphs(root, part, len(paragraphs)))
            for tag, label in (
                ("altChunk", "external text content"),
                ("del", "deleted tracked text"),
                ("ins", "inserted tracked text"),
                ("drawing", "drawing or image content"),
            ):
                count = len(tuple(root.iter(WORD + tag)))
                if count:
                    unsupported.append(
                        f"{part}: {count} {label}; visual/revision review required"
                    )
        if "word/comments.xml" in names:
            unsupported.append(
                "word/comments.xml: review comments are excluded from document text"
            )
    return Document(
        hashlib.sha256(content).hexdigest(),
        tuple(paragraphs),
        parts,
        tuple(unsupported),
    )


def read_document(path: Path) -> Document:
    try:
        return _read_document(path)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as error:
        raise ValueError("Invalid DOCX archive or XML: " + str(error)) from error
