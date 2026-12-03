"""Read-only SQLite boundary for the research viewer."""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from citation_audit.ingestion import stage_path

ACTIVE = "r.id NOT IN (SELECT supersedes FROM records WHERE supersedes != '') AND json_extract(r.payload,'$.status') != 'retracted'"


@dataclass(frozen=True)
class Record:
    id: str
    title: str
    text: str
    citation: str
    url: str
    path: str
    sha256: str
    sources: tuple[str, ...]
    locator: str = ""
    pdf_page: int = 0
    language: str = "en"
    kind: str = ""
    date: str = ""
    count: int = 0
    image_reference: str = ""
    image_path: str = ""
    caption: str = ""
    bbox: tuple[float, ...] = ()
    bbox_page_width: float = 0
    bbox_page_height: float = 0
    status: str = ""
    verification: str = ""


@dataclass(frozen=True)
class SearchResult:
    records: tuple[Record, ...]
    total: int
    page: int
    size: int


def literal_query(value: str) -> str:
    """Treat user text as words or quoted phrases, never raw FTS syntax."""
    parts = re.findall(r'"([^"\n]+)"|(\w+)', value[:500], re.UNICODE)
    terms = [phrase or word for phrase, word in parts][:20]
    return " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)


def parse_record(payload: str, count: int = 0) -> Record:
    raw = json.loads(payload)
    attr = raw.get("attributes", {})
    uri = attr.get("canonical_url") or attr.get("source_url") or attr.get("uri", "")
    if not uri:
        uri = next(
            (
                v
                for v in raw.get("links", [])
                if v.startswith(("https://doi.org/", "https://arxiv.org/"))
            ),
            "",
        )
    return Record(
        str(raw["id"]),
        str(raw["title"]),
        str(raw["text"]),
        str(attr.get("full_citation", "")),
        str(uri),
        str(attr.get("repository_path") or attr.get("local_path", "")),
        str(attr.get("source_sha256") or attr.get("sha256", "")),
        tuple(raw.get("sources", [])),
        str(raw.get("locator", "")),
        int(attr.get("pdf_page", 0) or 0),
        str(raw.get("language", "en")),
        str(attr.get("source_kind", "")),
        str(attr.get("date") or raw.get("event_date", "")),
        count,
        next((s for s in raw.get("sources", []) if s.startswith("ref-image-")), ""),
        str(attr.get("asset_path", "")),
        str(attr.get("caption", "")),
        tuple(float(v) for v in attr.get("bbox", [])),
        float(attr.get("bbox_page_width", 0) or 0),
        float(attr.get("bbox_page_height", 0) or 0),
        str(raw.get("status", "")),
        str(
            attr.get("verification")
            or (
                "verified_transcription"
                if attr.get("transcription_verified")
                else "registry_record"
            )
        ),
    )


class Store:
    def __init__(self, root: Path, data_dir: Path | None = None):
        self.root = root.expanduser().resolve()
        self.data = (
            data_dir.expanduser().resolve()
            if data_dir is not None
            else self.root / "data"
        )

    def connect(self, kind: str) -> sqlite3.Connection:
        if kind not in ("quotes", "references", "publications"):
            raise ValueError("Unknown registry")
        db = sqlite3.connect(
            (self.data / (kind + ".sqlite")).as_uri() + "?mode=ro", uri=True, timeout=10
        )
        db.execute("PRAGMA query_only=ON")
        return db

    def connect_stage(self) -> sqlite3.Connection:
        db = sqlite3.connect(
            stage_path(self.root).as_uri() + "?mode=ro", uri=True, timeout=10
        )
        db.execute("PRAGMA query_only=ON")
        return db

    def version(self) -> tuple[int, ...]:
        stamps = tuple(
            (self.data / (kind + ".sqlite")).stat().st_mtime_ns
            for kind in ("quotes", "references", "publications")
        )
        path = stage_path(self.root)
        return stamps + ((path.stat().st_mtime_ns if path.exists() else 0),)

    @lru_cache(maxsize=2)
    def catalog(
        self, version: tuple[int, ...]
    ) -> tuple[tuple[Record, ...], tuple[Record, ...]]:
        with closing(self.connect("quotes")) as db:
            counts = dict(
                db.execute(
                    "SELECT s.value,count(*) FROM records r, json_each(r.payload,'$.sources') s WHERE "
                    + ACTIVE
                    + " GROUP BY s.value"
                )
            )
        with closing(self.connect("references")) as db:
            refs = tuple(
                parse_record(row[0])
                for row in db.execute("SELECT r.payload FROM records r WHERE " + ACTIVE)
            )
        with closing(self.connect("publications")) as db:
            pubs = tuple(
                parse_record(row[0])
                for row in db.execute(
                    "SELECT r.payload FROM records r WHERE "
                    + ACTIVE
                    + " ORDER BY r.title"
                )
            )
        by_source = {source: pub for pub in pubs for source in pub.sources}
        by_url = {pub.url: pub for pub in pubs if pub.url}
        documents = []
        for ref in refs:
            if not counts.get(ref.id) or not ref.id.startswith("ref-file-"):
                continue
            pub = by_source.get(ref.id) or by_url.get(ref.url)
            documents.append(
                replace(
                    ref,
                    title=pub.title if pub else ref.title,
                    citation=(
                        (pub.citation or pub.text)
                        if pub
                        else (ref.citation or ref.text)
                    ),
                    date=pub.date if pub else ref.date,
                    count=counts[ref.id],
                )
            )
        if stage_path(self.root).exists():
            with closing(self.connect_stage()) as db:
                staged = tuple(
                    parse_record(row[0], json.loads(row[0])["count"])
                    for row in db.execute("SELECT payload FROM documents")
                )
            documents.extend(staged)
            pubs += staged
        return tuple(sorted(documents, key=lambda row: row.title.casefold())), pubs

    def documents(self, query: str = "") -> tuple[Record, ...]:
        rows, _ = self.catalog(self.version())
        words = query.casefold().split()
        return tuple(
            row
            for row in rows
            if all(w in (row.title + " " + row.citation).casefold() for w in words)
        )

    def publications(self, query: str = "") -> tuple[Record, ...]:
        _, rows = self.catalog(self.version())
        words = query.casefold().split()
        return tuple(
            row
            for row in rows
            if all(w in (row.title + " " + row.text).casefold() for w in words)
        )

    def get(self, kind: str, identifier: str) -> Record | None:
        if identifier.startswith(("ref-upload-", "upload-quote-")):
            if not stage_path(self.root).exists():
                return None
            table = "records" if kind == "quotes" else "documents"
            with closing(self.connect_stage()) as db:
                row = db.execute(
                    "SELECT payload FROM " + table + " WHERE id=?", (identifier,)
                ).fetchone()
            return parse_record(row[0]) if row else None
        with closing(self.connect(kind)) as db:
            row = db.execute(
                "SELECT payload FROM records WHERE id=?", (identifier,)
            ).fetchone()
        return parse_record(row[0]) if row else None

    def document(self, identifier: str) -> Record | None:
        return next((row for row in self.documents() if row.id == identifier), None)

    def search(
        self,
        query: str,
        source: str = "",
        page: int = 1,
        size: int = 20,
        pdf_page: int = 0,
    ) -> SearchResult:
        if not (1 <= page <= 100000 and 1 <= size <= 100 and 0 <= pdf_page <= 100000):
            raise ValueError("Invalid pagination")
        expression = literal_query(query)
        params: list[str | int] = []
        table = "records r"
        condition = ACTIVE
        select = "r.payload,NULL,0"
        order = "r.created_at DESC,r.id"
        if expression:
            table = "records_fts JOIN records r ON r.rowid=records_fts.rowid"
            condition = "records_fts MATCH ? AND " + condition
            params.append("{title text} : (" + expression + ")")
            select = (
                "r.payload,snippet(records_fts,1,'','',' ... ',64),records_fts.rank"
            )
            # FTS5 rank is BM25; ordering directly lets LIMIT stop the ranked scan.
            order = "records_fts.rank"
        elif query.strip():
            return SearchResult((), 0, page, size)
        if source:
            condition += " AND EXISTS(SELECT 1 FROM json_each(r.payload,'$.sources') s WHERE s.value=?)"
            params.append(source)
            if not expression:
                order = (
                    "coalesce(json_extract(r.payload,'$.attributes.pdf_page'),0),"
                    "CASE WHEN json_extract(r.payload,'$.locator') LIKE '%block %' THEN "
                    "CAST(substr(json_extract(r.payload,'$.locator'),instr(json_extract(r.payload,'$.locator'),'block ')+6) AS INTEGER) "
                    "ELSE r.rowid END,r.id"
                )
        if pdf_page:
            condition += " AND json_extract(r.payload,'$.attributes.pdf_page')=?"
            params.append(pdf_page)
        connections = (
            [self.connect_stage]
            if source.startswith("ref-upload-")
            else [lambda: self.connect("quotes")]
        )
        if not source and stage_path(self.root).exists():
            connections.append(self.connect_stage)
        rows, total = [], 0
        for connect in connections:
            with closing(connect()) as db:
                total += db.execute(
                    "SELECT count(*) FROM " + table + " WHERE " + condition, params
                ).fetchone()[0]
                batch = db.execute(
                    "SELECT "
                    + select
                    + " FROM "
                    + table
                    + " WHERE "
                    + condition
                    + " ORDER BY "
                    + order
                    + " LIMIT ?",
                    (*params, page * size),
                ).fetchall()
                rows.extend(batch)
        if expression:
            rows.sort(key=lambda row: (row[2], json.loads(row[0])["id"]))
        elif len(connections) > 1:
            rows.sort(key=lambda row: json.loads(row[0])["id"])
        rows = rows[(page - 1) * size : page * size]
        records = tuple(parse_record(row[0]) for row in rows)
        if expression:
            records = tuple(
                replace(record, text=row[1] or record.text)
                for record, row in zip(records, rows)
            )
        return SearchResult(records, total, page, size)

    @lru_cache(maxsize=256)
    def document_pages(self, source: str, version: tuple[int, ...]) -> tuple[int, ...]:
        connect = (
            self.connect_stage
            if source.startswith("ref-upload-")
            else lambda: self.connect("quotes")
        )
        with closing(connect()) as db:
            rows = db.execute(
                "SELECT DISTINCT json_extract(r.payload,'$.attributes.pdf_page') FROM records r WHERE "
                + ACTIVE
                + " AND EXISTS(SELECT 1 FROM json_each(r.payload,'$.sources') s WHERE s.value=?)"
                + " ORDER BY 1",
                (source,),
            ).fetchall()
        return tuple(int(row[0]) for row in rows if row[0])

    def source_file(self, identifier: str) -> Path | None:
        record = self.get("references", identifier)
        if not record or not (record.path or record.image_path):
            return None
        path = (self.root / (record.image_path or record.path)).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            return None
        if path.suffix.lower() not in (
            ".pdf",
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".txt",
            ".md",
            ".docx",
            ".xlsx",
            ".json",
        ):
            return None
        return path
