"""Append-only machine-extracted staging; verified research registries stay read-only."""

import asyncio
import fcntl
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from citation_audit.hosted_process import ProcessLimits, run_bounded
from citation_audit.migrations import migrate_database

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
SUFFIXES = {".pdf", ".docx", ".txt", ".md"}


def stage_path(root: Path) -> Path:
    return root / "research/uploads/index.sqlite"


def initialize_stage(path: Path) -> None:
    """Apply versioned migrations to the separate staging index."""
    migrate_database(path, "staging")


async def extract_document(path: Path, limits: ProcessLimits | None = None) -> object:
    """Extract in an isolated process using the installed package runtime."""
    program = (
        "import asyncio,json,sys; from pathlib import Path; from dataclasses import asdict; "
        "from citation_audit.extraction import extract; "
        "result=asyncio.run(extract(Path(sys.argv[1]))); "
        "json.dump(asdict(result),sys.stdout,ensure_ascii=False)"
    )
    if limits is not None:
        return json.loads(
            await run_bounded(program, (str(path),), b"", limits, own_group=False)
        )
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        program,
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=180)
    except TimeoutError:
        process.kill()
        await process.communicate()
        raise ValueError("Document extraction exceeded 180 seconds") from None
    if process.returncode:
        raise ValueError(
            "Document extraction failed: " + stderr.decode(errors="replace")[-1000:]
        )
    return json.loads(stdout)


def normalize_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    if value and not re.fullmatch(r"10\.\d{4,9}/\S+", value):
        raise ValueError("DOI must be a DOI identifier or a doi.org URL")
    return "https://doi.org/" + value if value else ""


def index_bytes(
    store,
    filename: str,
    data: bytes,
    title: str = "",
    authors: str = "",
    year: str = "",
    doi: str = "",
    *,
    limits: ProcessLimits | None = None,
    upload_id: str | None = None,
) -> dict:
    if upload_id is not None and uuid.UUID(upload_id).hex != upload_id:
        raise ValueError("Invalid hosted upload identity")
    suffix = Path(filename).suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError("Supported files: PDF, DOCX, TXT, MD")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Upload must contain 1 byte to 50 MB")
    if suffix == ".pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a PDF")
    if suffix == ".docx" and not data.startswith(b"PK"):
        raise ValueError("The uploaded file is not a DOCX")
    if year and not re.fullmatch(r"\d{4}", year):
        raise ValueError("Year must contain four digits")
    for field in (title, authors, year, doi):
        if len(field) > 2000:
            raise ValueError("Bibliographic field exceeds 2000 characters")
    canonical = normalize_doi(doi)
    sha = hashlib.sha256(data).hexdigest()
    lock_path = store.root / "research/uploads/.ingestion.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        existing = next((d for d in store.documents() if d.sha256 == sha), None)
        if existing:
            return {
                "document_id": existing.id,
                "inserted": 0,
                "duplicate": True,
                "sha256": sha,
                "verification": existing.verification,
                "status": "already_indexed",
            }
        with tempfile.TemporaryDirectory(prefix="citation-upload-") as temporary:
            incoming = Path(temporary) / ("document" + suffix)
            incoming.write_bytes(data)
            extracted = asyncio.run(extract_document(incoming, limits))
        fragments = extracted["fragments"]
        if not fragments or not any(f["text"].strip() for f in fragments):
            raise ValueError(
                "No extractable text. Scanned PDFs require OCR before indexing"
            )
        now = datetime.now(UTC)
        directory = store.root / "research/uploads" / now.strftime("%Y-%m-%d") / sha
        directory.mkdir(parents=True, exist_ok=True)
        original = directory / ("original" + suffix)
        if original.exists():
            if hashlib.sha256(original.read_bytes()).hexdigest() != sha:
                raise ValueError("Archive hash conflict")
        else:
            with original.open("xb") as handle:
                handle.write(data)
        document_id = "ref-upload-" + (upload_id or sha)
        clean_title = title.strip() or Path(filename).stem
        citation = ". ".join(
            v for v in (authors.strip(), clean_title, year.strip(), canonical) if v
        )
        attributes = {
            "repository_path": str(original.relative_to(store.root)),
            "sha256": sha,
            "canonical_url": canonical,
            "full_citation": citation,
            "source_kind": "uploaded_document",
            "date": year,
            "verification": "machine_extracted",
            "transcription_verified": False,
            "visual_reading_verified": False,
            "original_filename": Path(filename).name,
            "extraction_notes": extracted.get("notes", []),
        }
        document = {
            "id": document_id,
            "title": clean_title,
            "text": citation,
            "status": "reported",
            "sources": [],
            "language": "und",
            "attributes": attributes,
            "count": len(fragments),
        }
        rows = []
        for order, fragment in enumerate(fragments, 1):
            qattr = {
                **attributes,
                "pdf_page": fragment["page"],
                "bbox": fragment["bbox"],
                "extraction_method": fragment["method"],
                "extraction_order": order,
            }
            quote = {
                "id": (
                    "upload-quote-" + uuid.uuid4().hex
                    if upload_id
                    else f"upload-quote-{sha}-{order:06d}"
                ),
                "title": clean_title + " - " + fragment["locator"],
                "text": fragment["text"],
                "status": "reported",
                "sources": [document_id],
                "locator": fragment["locator"],
                "language": "und",
                "attributes": qattr,
            }
            rows.append(quote)
        manifest = {
            "document": document,
            "fragments": rows,
            "extraction": extracted,
            "created_at": now.isoformat(),
            "verification": "machine_extracted",
        }
        manifest_path = directory / "extraction.json"
        if not manifest_path.exists():
            with manifest_path.open("x", encoding="utf-8") as handle:
                json.dump(manifest, handle, ensure_ascii=False, indent=2)
        stage = stage_path(store.root)
        initialize_stage(stage)
        with closing(sqlite3.connect(stage)) as db, db:
            db.execute(
                "INSERT INTO documents VALUES (?,?,?,?)",
                (
                    document_id,
                    sha,
                    json.dumps(document, ensure_ascii=False),
                    now.isoformat(),
                ),
            )
            db.executemany(
                "INSERT INTO records(id,title,text,meta,payload,created_at) VALUES (?,?,?,?,?,?)",
                [
                    (
                        q["id"],
                        q["title"],
                        q["text"],
                        "machine_extracted",
                        json.dumps(q, ensure_ascii=False),
                        now.isoformat(),
                    )
                    for q in rows
                ],
            )
        return {
            "document_id": document_id,
            "inserted": len(rows),
            "duplicate": False,
            "sha256": sha,
            "verification": "machine_extracted",
            "status": "indexed",
            "pages": extracted.get("pages", 0),
            "notes": extracted.get("notes", []),
        }
