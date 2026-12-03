"""Wire data for literal contextual evidence, separate from support judgments."""

from typing import Literal, TypedDict


class ContextPassage(TypedDict):
    quote_id: str
    text: str
    source_ids: list[str]
    citation: str
    url: str
    locator: str
    pdf_page: int
    sha256: str
    verification: str
    registry_verified: bool


FileStatus = Literal[
    "verified",
    "missing",
    "outside_library",
    "unsupported_file",
    "unrecorded_hash",
    "hash_mismatch",
]


class SourceEvidence(TypedDict):
    id: str
    title: str
    citation: str
    url: str
    doi: str
    source_path: str
    recorded_sha256: str
    actual_sha256: str
    file_status: FileStatus
    source_hash_matches: bool
    passage_hash_matches: bool
    file_url: str
    pdf_url: str
    verification: str


class SourceCandidate(TypedDict):
    id: str
    title: str
    citation: str
    url: str


class ContextCoverage(TypedDict):
    requested_surrounding: int
    indexed_passages: int
    excluded_passages: int
    selected_position: int
    has_more_before: bool
    has_more_after: bool
    window_limited: bool
    window_retrieved: bool
    text_truncated: bool
    full_source_coverage: Literal["unknown"]
    order_basis: str


class ContextNextStep(TypedDict):
    tool: str
    arguments: dict[str, str]
    purpose: str


class QuoteContext(TypedDict):
    status: Literal[
        "ready", "source_ambiguous", "source_unresolved", "source_unverified"
    ]
    selected: ContextPassage
    source: SourceEvidence | None
    source_candidates: list[SourceCandidate]
    unresolved_source_ids: list[str]
    preceding: list[ContextPassage]
    following: list[ContextPassage]
    coverage: ContextCoverage
    next_steps: list[ContextNextStep]
    limits: list[str]
