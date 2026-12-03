"""Bounded BM25 retrieval for prose candidates, separate from quotation proof."""

from contextlib import closing
from dataclasses import dataclass, replace

from .quote_matching import WORD, PassageMatch, closest_passage, find_match
from .quote_verification import _condition, _connections
from .store import Record, Store, parse_record

PARAGRAPH_CANDIDATE_BUDGET = 12


@dataclass(frozen=True)
class CandidateHit:
    record: Record
    match: PassageMatch


@dataclass(frozen=True)
class CandidateBatch:
    hits: tuple[CandidateHit, ...]
    examined: int


def retrieve_candidates(store: Store, text: str, source: str) -> CandidateBatch:
    terms = tuple(
        dict.fromkeys(match.group().casefold() for match in WORD.finditer(text))
    )
    if not terms:
        return CandidateBatch((), 0)
    chosen = sorted(terms, key=lambda term: (-len(term), term))[:32]
    expression = "{text} : (" + " OR ".join('"' + term + '"' for term in chosen) + ")"
    condition, parameters = _condition(source)
    records: list[tuple[Record, float]] = []
    for connect in _connections(store, source):
        with closing(connect()) as db:
            rows = db.execute(
                "SELECT r.payload,records_fts.rank FROM records_fts "
                "JOIN records r ON r.rowid=records_fts.rowid WHERE records_fts MATCH ? AND "
                + condition
                + " ORDER BY records_fts.rank,r.id LIMIT ?",
                (expression, *parameters, PARAGRAPH_CANDIDATE_BUDGET),
            )
            records.extend(
                (parse_record(payload), float(rank)) for payload, rank in rows
            )
    # BM25 ranks are not calibrated across independent indexes; preserve their
    # source identity and describe this as bounded candidate retrieval only.
    selected = sorted(records, key=lambda pair: (pair[1], pair[0].id))[
        :PARAGRAPH_CANDIDATE_BUDGET
    ]
    hits = []
    for record, _ in selected:
        match = find_match(record.text, text) or closest_passage(
            record.text, text, minimum_similarity=0.0
        )
        if match is not None:
            if match.kind == "closest_match":
                match = replace(match, kind="lexical_candidate")
            hits.append(CandidateHit(record, match))
    return CandidateBatch(tuple(hits), len(selected))
