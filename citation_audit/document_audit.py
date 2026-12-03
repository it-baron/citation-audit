"""Read-only full-document audit orchestration over the shared citation library."""

import re
from collections import Counter
from pathlib import Path

from .audit_models import (
    AuditReport,
    CitationResult,
    Counts,
    Coverage,
    Difference,
    Issue,
    Match,
    ParagraphResult,
    QuotationResult,
    ReferenceResult,
)
from .audit_sources import MARKER, _citations, _issue, _resolve
from .document_reader import Paragraph, read_document
from .paragraph_candidates import PARAGRAPH_CANDIDATE_BUDGET, retrieve_candidates
from .policy import Policy
from .quote_verification import _candidate, verify_quote
from .reference_audit import Reference, identities
from .store import Store

QUOTED = re.compile(r'"([^"\n]+)"|\u201c([^\u201d]+)\u201d|\u00ab([^\u00bb]+)\u00bb')
HEADING = re.compile(r"(?:\d+\.\s*)?(?:References|Bibliography)", re.I)


def _match(raw: dict) -> Match:
    """Convert the shared adapter's JSON DTO once at this boundary."""
    return Match(
        str(raw["source_id"]),
        str(raw["quote_id"]),
        str(raw["exact_quote"]),
        str(raw["citation"]),
        str(raw["url"]),
        str(raw["locator"]),
        int(raw["pdf_page"]),
        str(raw["sha256"]),
        str(raw["match_kind"]),
        float(raw["similarity"]),
        bool(raw["registry_verified"]),
        tuple(
            Difference(str(d["operation"]), str(d["input"]), str(d["source"]))
            for d in raw["diff"]
        ),
    )


def _query(
    store: Store, text: str, source: str, limit: int
) -> tuple[tuple[Match, ...], tuple[Match, ...], int]:
    result = verify_quote(store, text, source, limit)
    return (
        tuple(_match(row) for row in result["matches"]),
        tuple(_match(row) for row in result["alternatives"]),
        int(result["match_count"]),
    )


def _quote(
    text: str,
    origin: str,
    paragraph: int,
    citations: tuple[CitationResult, ...],
    store: Store,
    policy: Policy,
) -> tuple[QuotationResult, tuple[Issue, ...]]:
    matches, alternatives, issues = [], [], []
    match_count = 0
    sources = tuple(
        sorted({source for cite in citations for source in cite.source_ids})
    )
    numbers = tuple(sorted({cite.reference for cite in citations}))
    if len(text) > 5000:
        issues.append(
            _issue(
                policy,
                "unsupported_content",
                "Direct quotation exceeds 5000 characters",
                paragraph,
            )
        )
        return QuotationResult(text, origin, numbers, "incomplete", (), ()), tuple(
            issues
        )
    for source in sources:
        exact, nearby, count = _query(store, text, source, policy.top_matches)
        matches.extend(exact)
        alternatives.extend(nearby)
        match_count += count
    matches.sort(
        key=lambda item: (item.verdict != "exact_match", item.source_id, item.quote_id)
    )
    alternatives.sort(
        key=lambda item: (-item.lexical_similarity, item.source_id, item.quote_id)
    )
    accepted = tuple(
        m
        for m in matches
        if m.verdict == "exact_match" or policy.allow_formatting_matches
    )
    verdict = (
        accepted[0].verdict
        if accepted
        else "unresolved_source" if not sources else "no_exact_match"
    )
    if not accepted:
        issues.append(
            _issue(
                policy,
                "direct_quote_mismatch",
                "Quotation does not match the cited indexed source text",
                paragraph,
            )
        )
    else:
        declared = {page for cite in citations for page in cite.pdf_pages}
        if declared:
            relevant = tuple(
                m
                for m in accepted
                if any(
                    m.source_id in cite.source_ids and m.pdf_page in cite.pdf_pages
                    for cite in citations
                )
            )
            if not relevant:
                if match_count > len(matches):
                    issues.append(
                        _issue(
                            policy,
                            "locator_unchecked",
                            "Displayed matches are truncated; declared page has not been ruled out",
                            paragraph,
                        )
                    )
                elif all(m.pdf_page for m in accepted):
                    issues.append(
                        _issue(
                            policy,
                            "pdf_page_mismatch",
                            "Matching quote occurs outside declared PDF pages",
                            paragraph,
                        )
                    )
                else:
                    issues.append(
                        _issue(
                            policy,
                            "locator_unchecked",
                            "Matched passage has no PDF page",
                            paragraph,
                        )
                    )
        if not any(m.registry_verified for m in accepted):
            issues.append(
                _issue(
                    policy,
                    "unverified_transcription",
                    "Match uses machine-extracted or unverified indexed text",
                    paragraph,
                )
            )
    return (
        QuotationResult(
            text,
            origin,
            numbers,
            verdict,
            tuple(matches),
            tuple(alternatives[: policy.top_matches]),
            match_count,
            match_count > len(matches),
        ),
        tuple(issues),
    )


def _chunks(text: str) -> tuple[str, ...]:
    chunks = []
    remaining = text
    while remaining:
        boundary = min(5000, len(remaining))
        if boundary < len(remaining):
            whitespace = remaining.rfind(" ", 0, boundary)
            if whitespace > 0:
                boundary = whitespace
        part = remaining[:boundary].strip()
        if part:
            chunks.append(part)
        remaining = remaining[boundary:].lstrip()
    return tuple(chunks)


def _paragraph(
    paragraph: Paragraph,
    kind: str,
    references: tuple[ReferenceResult, ...],
    store: Store,
    policy: Policy,
) -> tuple[ParagraphResult, tuple[Issue, ...]]:
    if kind in ("bibliography", "heading", "blank"):
        issues = tuple(
            _issue(
                policy,
                "expectation_missing",
                "Explicit quotation expectation targets a non-prose paragraph",
                paragraph.index,
            )
            for expected in policy.expectations
            if expected.paragraph == paragraph.index
        )
        return (
            ParagraphResult(
                paragraph.index,
                paragraph.part,
                paragraph.location,
                kind,
                paragraph.text,
                (),
                (),
                (),
                0,
            ),
            issues,
        )
    citations, initial = _citations(paragraph, references, policy)
    issues = list(initial)
    if not citations:
        issues.append(
            _issue(
                policy,
                "uncited_paragraph",
                "No numbered citation; classify and review this paragraph",
                paragraph.index,
            )
        )
    quotations = []
    automatic = tuple(
        (next(group for group in match.groups() if group is not None), match.end())
        for match in QUOTED.finditer(paragraph.text)
    )
    for text, end in automatic:
        after = MARKER.search(paragraph.text, end)
        selected = (
            tuple(c for c in citations if after and c.marker == after[0]) or citations
        )
        result, found = _quote(
            text, "quoted_span", paragraph.index, selected, store, policy
        )
        quotations.append(result)
        issues.extend(found)
    for expected in (e for e in policy.expectations if e.paragraph == paragraph.index):
        if expected.text not in paragraph.text:
            issues.append(
                _issue(
                    policy,
                    "expectation_missing",
                    "Expected quotation is absent from the document paragraph",
                    paragraph.index,
                )
            )
            continue
        source = next(
            (r.source_ids for r in references if r.number == expected.reference), ()
        )
        selected = tuple(c for c in citations if c.reference == expected.reference)
        if expected.pdf_pages:
            selected = (
                CitationResult(
                    "policy expectation",
                    expected.reference,
                    "",
                    expected.pdf_pages,
                    "explicit_policy",
                    source,
                ),
            )
        elif not selected:
            selected = (
                CitationResult(
                    "policy expectation",
                    expected.reference,
                    "",
                    (),
                    "unchecked",
                    source,
                ),
            )
        result, found = _quote(
            expected.text,
            "policy_expectation",
            paragraph.index,
            selected,
            store,
            policy,
        )
        quotations.append(result)
        issues.extend(found)
    query = MARKER.sub("", paragraph.text).strip()
    chunks = _chunks(query)
    candidates: list[Match] = []
    examined = 0
    sources = tuple(sorted({s for c in citations for s in c.source_ids}))
    for chunk in chunks:
        for source in sources or ("",):
            batch = retrieve_candidates(store, chunk, source)
            examined += batch.examined
            candidates.extend(
                _match(_candidate(store, hit.record, hit.match, chunk, source))
                for hit in batch.hits
            )
    unique = {(m.source_id, m.quote_id, m.exact_quote): m for m in candidates}
    ranked = tuple(
        sorted(
            unique.values(),
            key=lambda m: (-m.lexical_similarity, m.source_id, m.quote_id),
        )[: policy.top_matches]
    )
    return (
        ParagraphResult(
            paragraph.index,
            paragraph.part,
            paragraph.location,
            kind,
            paragraph.text,
            citations,
            tuple(quotations),
            ranked,
            len(chunks),
            candidate_scope="cited_sources" if sources else "library",
            candidate_budget=PARAGRAPH_CANDIDATE_BUDGET,
            candidates_examined=examined,
        ),
        tuple(issues),
    )


def audit_document(path: Path, store: Store, policy: Policy) -> AuditReport:
    document = read_document(path)
    heading = next(
        (
            p.index
            for p in document.paragraphs
            if p.part == "word/document.xml" and HEADING.fullmatch(p.text.strip())
        ),
        0,
    )
    issues: list[Issue] = []
    if not heading:
        issues.append(
            _issue(
                policy,
                "unparsed_citation",
                "No References/Bibliography heading was found",
            )
        )
    references = []
    for paragraph in document.paragraphs:
        if (
            heading
            and paragraph.part == "word/document.xml"
            and paragraph.index > heading
        ):
            match = re.match(r"^\s*\[(\d+)\]\s*(.+)", paragraph.text)
            if match:
                references.append(
                    Reference(int(match[1]), paragraph.text, identities(paragraph.text))
                )
            elif paragraph.text.strip():
                issues.append(
                    _issue(
                        policy,
                        "unparsed_citation",
                        "Unnumbered bibliography paragraph",
                        paragraph.index,
                    )
                )
    if not references:
        issues.append(
            _issue(
                policy,
                "unparsed_citation",
                "No numbered bibliography entries were parsed",
            )
        )
    for number, count in Counter(r.number for r in references).items():
        if count > 1:
            issues.append(
                _issue(
                    policy,
                    "duplicate_reference",
                    "Duplicate bibliography number",
                    reference=number,
                )
            )
    documents = store.documents()
    resolved = []
    for reference in references:
        result, found = _resolve(reference, documents, store, policy)
        resolved.append(result)
        issues.extend(found)
    paragraphs = []
    for paragraph in document.paragraphs:
        kind = (
            "blank"
            if not paragraph.text.strip()
            else (
                "bibliography"
                if heading
                and paragraph.part == "word/document.xml"
                and paragraph.index > heading
                else (
                    "heading"
                    if paragraph.index == heading
                    or re.match(r"(?:heading|title)", paragraph.style, re.I)
                    else "text"
                )
            )
        )
        result, found = _paragraph(paragraph, kind, tuple(resolved), store, policy)
        paragraphs.append(result)
        issues.extend(found)
    for expected in policy.expectations:
        if expected.paragraph > len(paragraphs):
            issues.append(
                _issue(
                    policy,
                    "expectation_missing",
                    "Expected paragraph does not exist",
                    expected.paragraph,
                )
            )
    issues.extend(
        _issue(policy, "unsupported_content", note) for note in document.unsupported
    )
    all_quotes = tuple(q for p in paragraphs for q in p.quotations)
    severity = Counter(i.severity for i in issues)
    counts = Counts(
        len(paragraphs),
        len(references),
        sum(len(p.citations) for p in paragraphs),
        len(all_quotes),
        sum(q.verdict == "exact_match" for q in all_quotes),
        sum(q.verdict == "formatting_match" for q in all_quotes),
        severity["error"],
        severity["warning"],
        severity["review"],
    )
    return AuditReport(
        1,
        (
            "fail"
            if counts.errors
            else "review" if counts.warnings or counts.review else "pass"
        ),
        path.name,
        document.sha256,
        policy.sha256,
        counts,
        Coverage(
            document.parts,
            len(document.paragraphs),
            len(paragraphs),
            document.unsupported,
        ),
        tuple(resolved),
        tuple(paragraphs),
        tuple(issues),
        (
            "Lexical similarity is 0.75 ordered word similarity + 0.25 character similarity, not semantic confidence.",
            "BM25 retrieves candidates; exact matching is against indexed passages individually, not entire source files.",
            "Paragraph candidates compare at most 12 BM25-retrieved passages per query chunk and source; they are not exhaustive source support checks.",
            "Direct quotations are detected in paired double/curly/guillemet quotes or declared explicitly in policy.",
            "Printed page offsets are never inferred; page presence does not establish semantic relevance.",
            "Paraphrases and uncited prose require human semantic review; a pass is only a mechanical policy result.",
        ),
    )
