"""Immutable document audit results; scores describe text, never truth."""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    message: str
    paragraph: int = 0
    reference: int = 0


@dataclass(frozen=True)
class Difference:
    operation: str
    input: str
    source: str


@dataclass(frozen=True)
class Match:
    source_id: str
    quote_id: str
    exact_quote: str
    citation: str
    url: str
    locator: str
    pdf_page: int
    source_sha256: str
    verdict: str
    lexical_similarity: float
    registry_verified: bool
    differences: tuple[Difference, ...]


@dataclass(frozen=True)
class ReferenceResult:
    number: int
    text: str
    source_ids: tuple[str, ...]
    method: str
    source_hashes: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class CitationResult:
    marker: str
    reference: int
    pinpoint: str
    pdf_pages: tuple[int, ...]
    locator_basis: str
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class QuotationResult:
    text: str
    origin: str
    references: tuple[int, ...]
    verdict: str
    matches: tuple[Match, ...]
    alternatives: tuple[Match, ...]
    match_count: int = 0
    matches_truncated: bool = False


@dataclass(frozen=True)
class ParagraphResult:
    index: int
    part: str
    location: str
    kind: str
    text: str
    citations: tuple[CitationResult, ...]
    quotations: tuple[QuotationResult, ...]
    candidates: tuple[Match, ...]
    query_chunks: int
    semantic_support: str = "not_assessed"
    candidate_scope: str = "not_applicable"
    candidate_budget: int = 0
    candidates_examined: int = 0


@dataclass(frozen=True)
class Counts:
    paragraphs: int
    references: int
    citation_uses: int
    direct_quotes: int
    exact_quotes: int
    formatting_quotes: int
    errors: int
    warnings: int
    review: int


@dataclass(frozen=True)
class Coverage:
    parts: tuple[str, ...]
    paragraphs_read: int
    paragraphs_reported: int
    unsupported: tuple[str, ...]


@dataclass(frozen=True)
class AuditReport:
    schema_version: int
    status: str
    document_name: str
    document_sha256: str
    policy_sha256: str
    counts: Counts
    coverage: Coverage
    references: tuple[ReferenceResult, ...]
    paragraphs: tuple[ParagraphResult, ...]
    issues: tuple[Issue, ...]
    limits: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)
