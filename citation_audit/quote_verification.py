"""Read-only registry adapter for exact quotations and lexical replacements."""

import json
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from functools import lru_cache
from urllib.parse import quote

from citation_audit.ingestion import stage_path
from citation_audit.quote_matching import (
    WORD,
    PassageMatch,
    closest_passage,
    describe_changes,
    find_match,
    normalize_layout,
)
from citation_audit.store import ACTIVE, Record, Store, parse_record

TEXT_ONLY = " AND r.id NOT LIKE 'quote-image-%' AND coalesce(json_extract(r.payload,'$.attributes.asset_path'),'')='' AND NOT EXISTS(SELECT 1 FROM json_each(r.payload,'$.sources') s WHERE s.value LIKE 'ref-image-%')"


@dataclass(frozen=True)
class Hit:
    identifier: str
    match: PassageMatch


@dataclass(frozen=True)
class Scan:
    hits: tuple[Hit, ...]
    count: int
    sources: frozenset[str]


def _connections(
    store: Store, source: str
) -> tuple[Callable[[], sqlite3.Connection], ...]:
    if source.startswith("ref-upload-"):
        return (store.connect_stage,)
    registered = (lambda: store.connect("quotes"),)
    return registered + (
        (store.connect_stage,) if not source and stage_path(store.root).exists() else ()
    )


def _condition(source: str) -> tuple[str, tuple[str, ...]]:
    condition = ACTIVE + TEXT_ONLY
    if source:
        return (
            condition
            + " AND EXISTS(SELECT 1 FROM json_each(r.payload,'$.sources') s WHERE s.value=?)",
            (source,),
        )
    return condition, ()


@lru_cache(maxsize=2)
def _normalized_rows(
    store: Store, staged: bool, version: tuple[int, ...]
) -> tuple[tuple[str, str, str], ...]:
    connect = store.connect_stage if staged else lambda: store.connect("quotes")
    with closing(connect()) as db:
        return tuple(
            (identifier, text, normalize_layout(text))
            for identifier, text in db.execute(
                "SELECT id,text FROM records ORDER BY rowid"
            )
        )


def _scan(store: Store, text: str, source: str, limit: int, exact: bool) -> Scan:
    validation, validation_parameters = _condition(source)
    table = "records r"
    condition = "instr(r.text,?)>0"
    parameters = (text,)
    anchor = max(re.findall(r"\b[A-Za-z0-9]+\b", text), key=len, default="")
    if anchor:
        table = "records_fts JOIN records r ON r.rowid=records_fts.rowid"
        condition = "records_fts MATCH ? AND " + condition
        parameters = ('{text} : "' + anchor + '"', *parameters)
    if source:
        condition += " AND instr(r.payload,?)>0"
        parameters += (source,)
    needle = normalize_layout(text)
    hits: list[Hit] = []
    count = 0
    sources: set[str] = set()
    for connect in _connections(store, source):
        with closing(connect()) as db:
            if exact:
                rows = (
                    (identifier, passage, "")
                    for identifier, passage in db.execute(
                        "SELECT r.id,r.text FROM "
                        + table
                        + " WHERE "
                        + condition
                        + " ORDER BY r.rowid",
                        parameters,
                    )
                )
            else:
                rows = _normalized_rows(
                    store, connect == store.connect_stage, store.version()
                )
            for identifier, passage, normalized in rows:
                match = find_match(passage, text, needle, normalized)
                if match is None or (exact and match.kind != "exact_match"):
                    continue
                # Large JSON payloads are inspected only for textual candidates.
                metadata = db.execute(
                    "SELECT json_extract(r.payload,'$.sources') FROM records r WHERE r.id=? AND "
                    + validation,
                    (identifier, *validation_parameters),
                ).fetchone()
                if metadata is None:
                    continue
                count += 1
                sources.update(json.loads(metadata[0] or "[]"))
                if len(hits) < limit:
                    hits.append(Hit(identifier, match))
    return Scan(tuple(hits), count, frozenset(sources))


def _candidate(
    store: Store, record: Record, match: PassageMatch, text: str, source: str
) -> dict:
    source_id = source or next(iter(record.sources), "")
    document = store.get("references", source_id) if source_id else None
    path = record.path or (document.path if document else "")
    literal = record.text[match.start : match.end]
    return {
        "quote_id": record.id,
        "source_id": source_id,
        "exact_quote": literal,
        "passage_text": record.text,
        "citation": record.citation
        or (document.citation or document.text if document else ""),
        "url": record.url or (document.url if document else ""),
        "locator": record.locator,
        "pdf_page": record.pdf_page,
        "pdf_url": (
            "/files/" + quote(source_id, safe="")
            if path.lower().endswith(".pdf") and source_id
            else ""
        ),
        "sha256": record.sha256 or (document.sha256 if document else ""),
        "verification": record.verification,
        "registry_verified": record.status == "verified"
        and record.verification != "machine_extracted",
        "match_kind": match.kind,
        "similarity": match.similarity,
        "diff": [asdict(change) for change in describe_changes(text, literal)],
    }


def _alternatives(store: Store, text: str, source: str, limit: int) -> list[dict]:
    terms = tuple(dict.fromkeys(match.group() for match in WORD.finditer(text)))
    if not terms:
        return []
    expression = (
        "{text} : ("
        + " OR ".join(
            '"' + term + '"' for term in sorted(terms, key=len, reverse=True)[:32]
        )
        + ")"
    )
    condition, parameters = _condition(source)
    candidates: list[tuple[Record, PassageMatch]] = []
    for connect in _connections(store, source):
        with closing(connect()) as db:
            rows = db.execute(
                "SELECT r.payload FROM records_fts JOIN records r ON r.rowid=records_fts.rowid WHERE records_fts MATCH ? AND "
                + condition
                + " ORDER BY records_fts.rank LIMIT 150",
                (expression, *parameters),
            )
            for row in rows:
                record = parse_record(row[0])
                match = closest_passage(record.text, text)
                if match is not None:
                    candidates.append((record, match))
    candidates.sort(key=lambda item: (-item[1].similarity, item[0].id))
    return [
        _candidate(store, record, match, text, source)
        for record, match in candidates[:limit]
    ]


def verify_quote(store: Store, text: str, source: str = "", limit: int = 5) -> dict:
    """Return registry-text evidence without promoting lexical similarity to proof."""
    if not isinstance(text, str) or not text.strip() or len(text) > 5000:
        raise ValueError("Text must contain 1 to 5000 characters and cannot be blank")
    if not isinstance(source, str):
        raise ValueError("Source must be a document identifier string")
    try:
        text.encode("utf-8")
        source.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(
            "Text and source must contain valid Unicode characters"
        ) from error
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Limit must be an integer from 1 to 10")
    if source and store.get("references", source) is None:
        raise KeyError("Unknown document")
    scan = _scan(store, text, source, limit, exact=True)
    if not scan.count:
        scan = _scan(store, text, source, limit, exact=False)
    matches = []
    for hit in scan.hits:
        record = store.get("quotes", hit.identifier)
        if record is None:
            raise RuntimeError("Matching passage disappeared from the registry")
        matches.append(_candidate(store, record, hit.match, text, source))
    alternatives = [] if matches else _alternatives(store, text, source, limit)
    verdict = (
        matches[0]["match_kind"]
        if matches
        else ("no_exact_match" if alternatives else "not_found")
    )
    messages = {
        "exact_match": "The input occurs verbatim in indexed passage text. Use the returned source and locator.",
        "formatting_match": "Only documented PDF layout differences match. Use exact_quote to retain the literal source characters.",
        "no_exact_match": "No exact indexed passage match. Review the literal alternatives and differences before replacing the quotation.",
        "not_found": "No matching or sufficiently close indexed passage was found; this does not prove absence from the complete source.",
    }
    chosen_sources = (
        scan.sources
        if matches
        else frozenset(item["source_id"] for item in alternatives)
    )
    return {
        "input_text": text,
        "verdict": verdict,
        "message": messages[verdict],
        "matches": matches,
        "alternatives": alternatives,
        "match_count": scan.count,
        "source_selection_required": len(chosen_sources) > 1,
        "scope": "Comparison against current indexed text passages, individually; image descriptions are excluded. match_count counts matching passage records. Alternatives use BM25 retrieval and lexical similarity, not confidence or semantic entailment. registry_verified reports stored transcription provenance; machine extraction is not verified transcription.",
    }
