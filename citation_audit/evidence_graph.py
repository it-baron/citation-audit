"""Validate declared graph structure and literal provenance, never scientific truth."""

from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .graph_models import Evidence, EvidenceGraph, Relation, read_graph
from .quote_context import get_quote_context
from .quote_matching import find_match
from .store import Store

LIMITS = (
    "Validation checks graph structure and active literal source provenance; it does not establish semantic support.",
    "The relation status and review note are declared assessments; validation never promotes proposed relations to reviewed.",
    "A declared context link is checked for referential integrity, not for whether a source's findings transfer to that context.",
    "Analogy candidates use declared problem, mechanism, tags and context differences, never model inference or confidence.",
    "Mutual analogy edges are allowed; this graph is not assumed to be acyclic.",
)


@dataclass(frozen=True)
class GraphIssue:
    code: str
    message: str
    entity_id: str
    severity: str = "error"


@dataclass(frozen=True)
class EvidenceCheck:
    relation_id: str
    claim_id: str
    context_id: str
    quote_id: str
    source_id: str
    declared_pdf_page: int | None
    actual_pdf_page: int | None
    declared_sha256: str
    actual_sha256: str
    literal_verdict: str
    context_status: str
    registry_verified: bool


@dataclass(frozen=True)
class GraphValidation:
    schema_version: int
    status: str
    graph_sha256: str
    problems: int
    contexts: int
    claims: int
    relations: int
    proposed_relations: int
    reviewed_relations: int
    issues: tuple[GraphIssue, ...]
    evidence_checks: tuple[EvidenceCheck, ...]
    limits: tuple[str, ...] = LIMITS
    graph_hash_basis: str = (
        "Canonical JSON with sorted object keys and declaration-order arrays"
    )
    semantic_support: str = "not_assessed_by_validator"

    def to_dict(self) -> dict:
        return asdict(self)


def _structure(graph: EvidenceGraph) -> tuple[GraphIssue, ...]:
    issues: list[GraphIssue] = []
    entities = (*graph.problems, *graph.contexts, *graph.claims, *graph.relations)
    for identifier, count in Counter(entity.id for entity in entities).items():
        if count > 1:
            issues.append(
                GraphIssue(
                    "duplicate_id",
                    "IDs must be unique across graph entities",
                    identifier,
                )
            )
    problems = {problem.id for problem in graph.problems}
    contexts = {context.id for context in graph.contexts}
    claims = {claim.id: claim for claim in graph.claims}
    for claim in graph.claims:
        if claim.problem_id not in problems:
            issues.append(
                GraphIssue(
                    "unknown_problem", "Claim problem_id does not exist", claim.id
                )
            )
        if not claim.context_ids:
            issues.append(
                GraphIssue(
                    "missing_context",
                    "Claim needs at least one declared context",
                    claim.id,
                )
            )
        if len(set(claim.context_ids)) != len(claim.context_ids):
            issues.append(
                GraphIssue("duplicate_context", "Claim repeats a context ID", claim.id)
            )
        if any(identifier not in contexts for identifier in claim.context_ids):
            issues.append(
                GraphIssue(
                    "unknown_context", "Claim refers to a missing context", claim.id
                )
            )
    for relation in graph.relations:
        if relation.target.kind != "claim" or relation.target.id not in claims:
            issues.append(
                GraphIssue(
                    "invalid_target",
                    "Relation target must be an existing claim",
                    relation.id,
                )
            )
        if relation.type == "analogous_to":
            expected_claims = {relation.origin.id, relation.target.id}
            if relation.origin.kind != "claim" or relation.origin.id not in claims:
                issues.append(
                    GraphIssue(
                        "invalid_origin",
                        "Analogy origin must be an existing claim",
                        relation.id,
                    )
                )
            if relation.origin.id == relation.target.id:
                issues.append(
                    GraphIssue(
                        "self_analogy",
                        "An analogy must connect two different claims",
                        relation.id,
                    )
                )
        else:
            expected_claims = {relation.target.id}
            if relation.origin.kind != "quote":
                issues.append(
                    GraphIssue(
                        "invalid_origin",
                        "Support, qualification and contradiction start at a quote",
                        relation.id,
                    )
                )
        if not relation.evidence:
            issues.append(
                GraphIssue(
                    "missing_evidence",
                    "Every relation needs literal evidence",
                    relation.id,
                )
            )
        if relation.status == "reviewed" and not relation.review_note.strip():
            issues.append(
                GraphIssue(
                    "missing_review_note",
                    "Reviewed relations require a recorded assessment note",
                    relation.id,
                )
            )
        attached = {evidence.claim_id for evidence in relation.evidence}
        if relation.type == "analogous_to" and not expected_claims.issubset(attached):
            issues.append(
                GraphIssue(
                    "analogy_evidence_missing",
                    "Analogy evidence must cover both endpoint claims",
                    relation.id,
                )
            )
        for evidence in relation.evidence:
            if evidence.claim_id not in expected_claims:
                issues.append(
                    GraphIssue(
                        "evidence_claim_mismatch",
                        "Evidence must be attached to a relation endpoint claim",
                        relation.id,
                    )
                )
            claim = claims.get(evidence.claim_id)
            if (
                claim is None
                or evidence.context_id not in claim.context_ids
                or evidence.context_id not in contexts
            ):
                issues.append(
                    GraphIssue(
                        "evidence_context_mismatch",
                        "Evidence context must belong to its declared claim",
                        relation.id,
                    )
                )
            if (
                relation.type != "analogous_to"
                and evidence.quote_id != relation.origin.id
            ):
                issues.append(
                    GraphIssue(
                        "evidence_origin_mismatch",
                        "Evidence quote must match the relation's quote origin",
                        relation.id,
                    )
                )
    supported = {e.claim_id for r in graph.relations for e in r.evidence}
    for claim in graph.claims:
        if claim.id not in supported:
            issues.append(
                GraphIssue(
                    "claim_without_evidence",
                    "No declared relation supplies evidence for this claim",
                    claim.id,
                    "warning",
                )
            )
    return tuple(issues)


def _check_evidence(
    relation: Relation, evidence: Evidence, context: dict
) -> tuple[EvidenceCheck, tuple[GraphIssue, ...]]:
    issues: list[GraphIssue] = []
    selected = context["selected"]
    source = context["source"] or {}
    actual_hash = str(source.get("actual_sha256", ""))
    actual_page = int(selected["pdf_page"]) or None
    matched = find_match(str(selected["text"]), evidence.text)
    literal = matched.kind if matched is not None else "not_found"
    if context["status"] != "ready":
        issues.append(
            GraphIssue(
                "source_context_not_ready",
                "Quote context: " + str(context["status"]),
                relation.id,
            )
        )
    if source.get("id") != evidence.source_id:
        issues.append(
            GraphIssue(
                "source_mismatch",
                "Evidence source ID differs from the quote's resolved source",
                relation.id,
            )
        )
    if actual_hash != evidence.sha256 or selected["sha256"] != evidence.sha256:
        issues.append(
            GraphIssue(
                "source_hash_mismatch",
                "Evidence hash differs from active source bytes or passage provenance",
                relation.id,
            )
        )
    if actual_page != evidence.pdf_page:
        issues.append(
            GraphIssue(
                "page_mismatch",
                "Declared physical PDF page differs from the indexed passage",
                relation.id,
            )
        )
    if (
        str(source.get("source_path", "")).lower().endswith(".pdf")
        and evidence.pdf_page is None
    ):
        issues.append(
            GraphIssue(
                "missing_pdf_page",
                "PDF evidence requires a physical page number",
                relation.id,
            )
        )
    if evidence.locator and evidence.locator != selected["locator"]:
        issues.append(
            GraphIssue(
                "locator_mismatch",
                "Declared locator differs from the recorded locator",
                relation.id,
            )
        )
    if literal != "exact_match":
        issues.append(
            GraphIssue(
                "literal_mismatch",
                "Evidence text is not a verbatim excerpt of its indexed quote",
                relation.id,
            )
        )
    verified = bool(selected["registry_verified"])
    if not verified:
        issues.append(
            GraphIssue(
                "unverified_transcription",
                "Indexed transcription is not recorded as verified",
                relation.id,
                "warning",
            )
        )
    return (
        EvidenceCheck(
            relation.id,
            evidence.claim_id,
            evidence.context_id,
            evidence.quote_id,
            evidence.source_id,
            evidence.pdf_page,
            actual_page,
            evidence.sha256,
            actual_hash,
            literal,
            str(context["status"]),
            verified,
        ),
        tuple(issues),
    )


def validate_graph(graph: EvidenceGraph, store: Store) -> GraphValidation:
    issues = list(_structure(graph))
    checks = []
    cached: dict[str, dict] = {}
    rejected: dict[str, str] = {}
    for relation in graph.relations:
        for evidence in relation.evidence:
            if evidence.quote_id not in cached and evidence.quote_id not in rejected:
                try:
                    cached[evidence.quote_id] = get_quote_context(
                        store, evidence.quote_id, surrounding=0
                    )
                except (KeyError, ValueError) as error:
                    rejected[evidence.quote_id] = str(error)
            if evidence.quote_id in rejected:
                issues.append(
                    GraphIssue(
                        "invalid_quote", rejected[evidence.quote_id], relation.id
                    )
                )
                continue
            checked, found = _check_evidence(
                relation, evidence, cached[evidence.quote_id]
            )
            checks.append(checked)
            issues.extend(found)
    return GraphValidation(
        1,
        "invalid" if any(i.severity == "error" for i in issues) else "valid",
        graph.sha256,
        len(graph.problems),
        len(graph.contexts),
        len(graph.claims),
        len(graph.relations),
        sum(r.status == "proposed" for r in graph.relations),
        sum(r.status == "reviewed" for r in graph.relations),
        tuple(issues),
        tuple(checks),
    )


def query_graph(
    graph_path: Path,
    store: Store,
    *,
    problem: str = "",
    context: str = "",
    query: str = "",
    analogous_to: str = "",
    limit: int = 20,
) -> dict:
    from .graph_search import search_graph

    graph = read_graph(graph_path)
    validation = validate_graph(graph, store)
    if validation.status != "valid":
        return {
            "status": "invalid",
            "validation": validation.to_dict(),
            "claims": [],
            "analogy_candidates": [],
        }
    found = search_graph(
        graph,
        problem=problem,
        context=context,
        query=query,
        analogous_to=analogous_to,
        limit=limit,
    )
    return {"status": "valid", "validation": validation.to_dict(), **found}
