"""Read-only DOCX citation and source-version audit; no semantic proof is inferred."""

import hashlib
import json
import re
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit
from xml.etree import ElementTree as ET

from .ingestion import stage_path

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ACTIVE = "r.id NOT IN (SELECT supersedes FROM records WHERE supersedes != '') AND json_extract(r.payload,'$.status') != 'retracted'"
URL = re.compile(r"https?://[^\s<>\"\u201c\u201d]+", re.IGNORECASE)
DOI = re.compile(r"10\.\d{4,9}/[^\s<>\"\u201c\u201d]+", re.IGNORECASE)
ARXIV = re.compile(
    r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}|[a-z.-]+/\d{7})(?:v\d+)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Reference:
    number: int
    text: str
    identities: tuple[str, ...]


@dataclass(frozen=True)
class Citation:
    marker_index: int
    paragraph: int
    marker: str
    reference: int
    pinpoint: str


def clean_tail(value: str) -> str:
    return value.rstrip(".,;]")


def identities(text: str) -> tuple[str, ...]:
    found = {
        "doi:" + unquote(clean_tail(m.group(0))).lower() for m in DOI.finditer(text)
    }
    found.update("arxiv:" + m.group(1).lower() for m in ARXIV.finditer(text))
    for match in URL.finditer(text):
        value = clean_tail(match.group(0))
        parsed = urlsplit(value)
        if parsed.hostname and not (DOI.search(value) or ARXIV.search(value)):
            found.add(
                "url:"
                + urlunsplit(
                    (
                        parsed.scheme.lower(),
                        parsed.netloc.lower(),
                        parsed.path.rstrip("/"),
                        parsed.query,
                        "",
                    )
                )
            )
    return tuple(sorted(found))


def expand_numbers(token: str) -> tuple[int, ...]:
    result = []
    for piece in token.split(","):
        limits = re.split(r"[-\u2013]", piece.strip())
        if len(limits) == 1:
            result.append(int(limits[0]))
        elif len(limits) == 2 and int(limits[0]) <= int(limits[1]) <= 10000:
            result.extend(range(int(limits[0]), int(limits[1]) + 1))
        else:
            raise ValueError("Invalid citation range: " + token)
    return tuple(result)


def citation_parts(marker: str) -> tuple[tuple[int, str], ...]:
    groups = []
    for part in marker[1:-1].split(";"):
        match = re.match(r"\s*(\d+(?:\s*[,\-\u2013]\s*\d+)*)", part)
        if match:
            groups.append(
                (expand_numbers(match.group(1)), part[match.end() :].strip(" ,"))
            )
        elif groups and part.strip():
            numbers, tail = groups[-1]
            groups[-1] = (numbers, tail + "; " + part.strip())
        else:
            raise ValueError("Unrecognized citation: " + marker)
    result = []
    for numbers, tail in groups:
        pinpoint = (
            tail
            if re.search(
                r"\b(?:pp?\.|pages?|sec(?:tion)?s?\.?|ch(?:apter)?s?\.?|paras?\.)|[\u00a7]",
                tail,
                re.IGNORECASE,
            )
            else ""
        )
        result.extend((number, pinpoint) for number in numbers)
    return tuple(result)


def parse_document(
    paragraphs: tuple[str, ...],
) -> tuple[tuple[Reference, ...], tuple[Citation, ...], tuple[str, ...]]:
    heading = next(
        (
            i
            for i, p in enumerate(paragraphs)
            if re.fullmatch(
                r"(?:\d+\.\s*)?(?:References|Bibliography)", p.strip(), re.IGNORECASE
            )
        ),
        -1,
    )
    if heading < 0:
        raise ValueError("A numbered References/Bibliography section was not found")
    references = []
    for text in paragraphs[heading + 1 :]:
        match = re.match(r"^\s*\[(\d+)\]\s*(.+)", text)
        if match:
            references.append(Reference(int(match[1]), text, identities(text)))
    citations, unrecognized = [], []
    marker_index = 0
    for index, text in enumerate(paragraphs[:heading], 1):
        for match in re.finditer(r"\[\d[^\]]*\]", text):
            marker = match[0]
            marker_index += 1
            try:
                parts = citation_parts(marker)
            except ValueError:
                unrecognized.append(marker)
                continue
            citations.extend(
                Citation(marker_index, index, marker, number, locator)
                for number, locator in parts
            )
    return tuple(references), tuple(citations), tuple(unrecognized)


def read_docx(path: Path) -> tuple[str, ...]:
    if path.suffix.lower() != ".docx":
        raise ValueError("Reference auditing currently accepts DOCX files")
    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("DOCX exceeds the 50 MiB audit limit")
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > 20 * 1024 * 1024:
            raise ValueError("DOCX text exceeds the 20 MiB expanded limit")
        document = ET.fromstring(archive.read(info))
    return tuple(
        "".join(node.text or "" for node in p.iter(WORD + "t"))
        for p in document.iter(WORD + "p")
    )


def registry_records(
    root: Path, kind: str, data_dir: Path | None = None
) -> tuple[dict, ...]:
    path = (data_dir if data_dir is not None else root / "data") / (kind + ".sqlite")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        records = tuple(
            json.loads(row[0])
            for row in db.execute("SELECT r.payload FROM records r WHERE " + ACTIVE)
        )
    staging = stage_path(root)
    if kind in ("references", "publications") and staging.exists():
        with closing(sqlite3.connect(staging.as_uri() + "?mode=ro", uri=True)) as db:
            records += tuple(
                json.loads(row[0])
                for row in db.execute("SELECT payload FROM documents")
            )
    return records


def record_identities(record: dict) -> frozenset[str]:
    attr = record.get("attributes", {})
    values = tuple(record.get("links", [])) + tuple(
        str(attr.get(key, ""))
        for key in ("canonical_url", "source_url", "uri", "doi", "full_citation")
    )
    return frozenset(identity for value in values for identity in identities(value))


def identities_conflict(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    """Only compare identifiers of the same kind; a URL is not a DOI."""
    for prefix in ("doi:", "arxiv:"):
        first = {value for value in left if value.startswith(prefix)}
        second = {value for value in right if value.startswith(prefix)}
        if first and second and not first.intersection(second):
            return True
    return False


def metadata_match(reference: Reference, record: dict) -> bool:
    """Explicit fallback for records with omitted identifiers, never a DOI match."""
    keys = record_identities(record)
    if identities_conflict(reference.identities, tuple(keys)):
        return False
    quoted = re.search(r'["\u201c]([^"\u201d]+)["\u201d]', reference.text)
    if not quoted:
        return False
    title = " ".join(quoted[1].strip(" ,.").casefold().split())
    attr = record.get("attributes", {})
    recorded_title = " ".join(
        str(attr.get("title") or record.get("title", ""))
        .strip(" ,.")
        .casefold()
        .split()
    )
    if len(title) < 20 or title != recorded_title:
        return False
    year = re.match(r"(\d{4})", str(attr.get("date", "")))
    authors = attr.get("authors", [])
    if (
        not year
        or not re.search(r"\b" + year[1] + r"\b", reference.text)
        or not authors
    ):
        return False
    surname = re.findall(r"[\w'-]+", str(authors[0]))
    return bool(
        surname
        and re.search(
            r"\b" + re.escape(surname[-1]) + r"\b",
            reference.text[: quoted.start()],
            re.IGNORECASE,
        )
    )


def quote_counts(root: Path, data_dir: Path | None = None) -> dict[str, int]:
    paths = ((data_dir if data_dir is not None else root / "data") / "quotes.sqlite",)
    staging = stage_path(root)
    if staging.exists():
        paths += (staging,)
    counts: Counter[str] = Counter()
    for path in paths:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            counts.update(
                {
                    str(sha): count
                    for sha, count in db.execute(
                        "SELECT json_extract(r.payload,'$.attributes.sha256'),count(*) FROM records r WHERE "
                        + ACTIVE
                        + " GROUP BY 1"
                    )
                    if sha
                }
            )
    return dict(counts)


def source_version(root: Path, record: dict, counts: dict[str, int]) -> dict:
    attr = record.get("attributes", {})
    recorded_sha = str(attr.get("sha256", ""))
    relative = str(attr.get("repository_path") or attr.get("local_path") or "")
    path = (root / relative).resolve() if relative else None
    accessible = bool(path and path.is_relative_to(root) and path.is_file())
    actual = (
        hashlib.sha256(path.read_bytes()).hexdigest() if accessible and path else ""
    )
    return {
        "reference_id": record["id"],
        "source_path": relative,
        "recorded_sha256": recorded_sha,
        "file_exists": accessible,
        "actual_sha256": actual,
        "hash_matches": bool(recorded_sha and actual == recorded_sha),
        "registered_quote_count": counts.get(recorded_sha, 0),
        "version": attr.get("version")
        or attr.get("source_version")
        or "Version not specified in registry metadata",
    }


def audit_references(
    root: Path, document_path: str, data_dir: Path | None = None
) -> dict:
    root = root.resolve()
    document = (root / document_path).resolve()
    if not document.is_relative_to(root) or not document.is_file():
        raise ValueError("Document must be an existing DOCX within the library")
    paragraphs = read_docx(document)
    references, citations, unrecognized = parse_document(paragraphs)
    registry_refs, registry_pubs = (
        registry_records(root, "references", data_dir),
        registry_records(root, "publications", data_dir),
    )
    indexed_refs = tuple((row, record_identities(row)) for row in registry_refs)
    indexed_pubs = tuple((row, record_identities(row)) for row in registry_pubs)
    counts = quote_counts(root, data_dir)
    rows = []
    for ref in references:
        matched_refs = tuple(
            row
            for row, keys in indexed_refs
            if keys.intersection(ref.identities)
            and not identities_conflict(ref.identities, tuple(keys))
        )
        pubs = tuple(
            row
            for row, keys in indexed_pubs
            if keys.intersection(ref.identities)
            and not identities_conflict(ref.identities, tuple(keys))
        )
        match_method = "canonical_identifier" if matched_refs or pubs else "not_found"
        if not matched_refs and not pubs:
            matched_refs = tuple(
                row for row in registry_refs if metadata_match(ref, row)
            )
            pubs = tuple(row for row in registry_pubs if metadata_match(ref, row))
            if matched_refs or pubs:
                match_method = "exact_title_year_author_metadata"
        reference_ids = tuple(row["id"] for row in matched_refs)
        linked_ids = set(reference_ids).union(
            source for pub in pubs for source in pub.get("sources", [])
        )
        files = tuple(
            row
            for row in registry_refs
            if row["id"] in linked_ids
            and row.get("attributes", {}).get("sha256")
            and not row["id"].startswith("ref-image-")
            and not row.get("attributes", {}).get("asset_path")
        )
        versions = [source_version(root, row, counts) for row in files]
        rows.append(
            {
                **asdict(ref),
                "reference_registry_ids": reference_ids,
                "publication_registry_ids": tuple(row["id"] for row in pubs),
                "identity_match_method": match_method,
                "source_versions": versions,
                "registered": bool(reference_ids or pubs),
                "has_hash_verified_text": any(
                    v["hash_matches"] and v["registered_quote_count"] for v in versions
                ),
            }
        )
    declared = {ref.number for ref in references}
    used = {cite.reference for cite in citations}
    sha = hashlib.sha256(document.read_bytes()).hexdigest()
    duplicate_numbers = [
        number
        for number, count in Counter(ref.number for ref in references).items()
        if count > 1
    ]
    return {
        "document_path": str(document),
        "document_sha256": sha,
        "bibliography_count": len(references),
        "citation_markers": len({c.marker_index for c in citations}),
        "source_uses": len(citations),
        "sources_used": len(used),
        "references_registered": sum(row["registered"] for row in rows),
        "identity_match_methods": dict(
            Counter(row["identity_match_method"] for row in rows)
        ),
        "references_with_hash_verified_text": sum(
            row["has_hash_verified_text"] for row in rows
        ),
        "uses_with_pinpoints": sum(bool(c.pinpoint) for c in citations),
        "uses_without_pinpoints": sum(not c.pinpoint for c in citations),
        "undefined_reference_numbers": sorted(used - declared),
        "uncited_reference_numbers": sorted(declared - used),
        "duplicate_reference_numbers": duplicate_numbers,
        "unrecognized_markers": unrecognized,
        "references": rows,
        "citation_occurrences": [asdict(c) for c in citations],
        "limits": [
            "Pinpoint presence is checked; its semantic relevance and page correctness require passage-level source checking.",
            "Registry identity and byte hashes do not establish that a source supports the claim.",
            "Article/manuscript versions remain distinct; page offsets are never inferred.",
            "Metadata fallbacks require exact title, year and first-author surname; they are not DOI matches.",
            "Only numbered inline references and a References/Bibliography section are parsed.",
        ],
    }
