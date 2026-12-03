"""Resolve cited source versions and explicit page locators without guessing."""

import hashlib
import re

from .audit_models import CitationResult, Issue, ReferenceResult
from .document_reader import Paragraph
from .policy import Policy
from .reference_audit import (
    Reference,
    citation_parts,
    expand_numbers,
    identities,
    identities_conflict,
)
from .store import Record, Store

MARKER = re.compile(r"\[\d[^\]]*\]")


def _issue(
    policy: Policy, code: str, message: str, paragraph: int = 0, reference: int = 0
) -> Issue:
    return Issue(code, policy.severity(code), message, paragraph, reference)


def _resolve(
    reference: Reference, documents: tuple[Record, ...], store: Store, policy: Policy
) -> tuple[ReferenceResult, tuple[Issue, ...]]:
    override = policy.source_for(reference.number)
    method = "unresolved"
    issues: list[Issue] = []
    keys = set(reference.identities)
    if override:
        selected = tuple(d for d in documents if d.id == override)
        method = "explicit_source_override"
        for doc in selected:
            source_keys = set(identities(doc.url + " " + doc.citation))
            if identities_conflict(tuple(keys), tuple(source_keys)):
                issues.append(
                    _issue(
                        policy,
                        "source_identity_mismatch",
                        "Explicit source identifiers conflict with bibliography",
                        reference=reference.number,
                    )
                )
    else:
        selected = tuple(
            d
            for d in documents
            if keys.intersection(identities(d.url + " " + d.citation))
            and not identities_conflict(
                tuple(keys), identities(d.url + " " + d.citation)
            )
        )
        if selected:
            method = "canonical_identifier"
        else:
            text = " ".join(reference.text.casefold().split())
            selected = tuple(
                d
                for d in documents
                if len(d.title) >= 20
                and " ".join(d.title.casefold().strip(" .").split()) in text
                and re.match(r"\d{4}", d.date)
                and re.search(r"\b" + re.escape(d.date[:4]) + r"\b", text)
                and not identities_conflict(
                    tuple(keys), identities(d.url + " " + d.citation)
                )
            )
            if selected:
                method = "exact_title_year"
    if not selected:
        issues.append(
            _issue(
                policy,
                "missing_source",
                "No indexed source resolves this reference",
                reference=reference.number,
            )
        )
    elif len(selected) > 1:
        issues.append(
            _issue(
                policy,
                "ambiguous_source",
                "Multiple source versions; declare a source override",
                reference=reference.number,
            )
        )
    hashes = []
    for doc in selected:
        path = store.source_file(doc.id)
        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path else ""
        hashes.append((doc.id, actual))
        if not doc.sha256 or actual != doc.sha256:
            issues.append(
                _issue(
                    policy,
                    "source_hash_mismatch",
                    "Source bytes absent or differ from registry hash",
                    reference=reference.number,
                )
            )
    return (
        ReferenceResult(
            reference.number,
            reference.text,
            tuple(d.id for d in selected),
            method,
            tuple(hashes),
        ),
        tuple(issues),
    )


def _pages(locator: str, number: int, policy: Policy) -> tuple[tuple[int, ...], str]:
    pattern = r"\b(PDF\s+)?pp?\.\s*(\d+(?:\s*[-\u2013,]\s*\d+)*)"
    match = re.search(pattern, locator, re.I)
    if not match:
        return (), "unchecked"
    pages = tuple(sorted(set(expand_numbers(match[2]))))
    if any(page < 1 for page in pages):
        raise ValueError("Physical PDF pages start at one")
    if match[1]:
        return pages, "explicit_pdf_pages"
    mapped = tuple(policy.pdf_for(number, page) for page in pages)
    if all(mapped):
        return tuple(sorted(set(mapped))), "explicit_printed_page_map"
    return (), "printed_pages_unmapped"


def _citations(
    paragraph: Paragraph, refs: tuple[ReferenceResult, ...], policy: Policy
) -> tuple[tuple[CitationResult, ...], tuple[Issue, ...]]:
    citations, issues = [], []
    by_number = {ref.number: ref for ref in refs}
    for marker in MARKER.finditer(paragraph.text):
        try:
            parts = citation_parts(marker[0])
        except ValueError:
            issues.append(
                _issue(policy, "unparsed_citation", marker[0], paragraph.index)
            )
            continue
        for number, locator in parts:
            reference = by_number.get(number)
            if reference is None:
                issues.append(
                    _issue(
                        policy,
                        "undefined_reference",
                        marker[0],
                        paragraph.index,
                        number,
                    )
                )
            if not locator:
                issues.append(
                    _issue(
                        policy, "missing_locator", marker[0], paragraph.index, number
                    )
                )
            try:
                pages, basis = _pages(locator, number, policy)
            except ValueError:
                pages, basis = (), "invalid"
                issues.append(
                    _issue(
                        policy,
                        "unparsed_citation",
                        "Invalid page range: " + locator,
                        paragraph.index,
                        number,
                    )
                )
            if locator and not pages:
                issues.append(
                    _issue(
                        policy,
                        "locator_unchecked",
                        "No explicit PDF-page mapping: " + locator,
                        paragraph.index,
                        number,
                    )
                )
            citations.append(
                CitationResult(
                    marker[0],
                    number,
                    locator,
                    pages,
                    basis,
                    reference.source_ids if reference else (),
                )
            )
    return tuple(citations), tuple(issues)
