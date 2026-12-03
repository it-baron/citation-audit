"""Pure graph search and explicit metadata-based analogy suggestions."""

import re
from dataclasses import asdict

from .graph_models import Claim, EvidenceGraph, ResearchContext


def _tokens(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", text.casefold()))


def _claim_text(graph: EvidenceGraph, claim: Claim) -> str:
    problem = next((p.question for p in graph.problems if p.id == claim.problem_id), "")
    contexts = tuple(c for c in graph.contexts if c.id in claim.context_ids)
    return " ".join(
        (
            claim.text,
            claim.mechanism,
            *claim.tags,
            problem,
            *(
                value
                for c in contexts
                for value in (c.domain, c.task, c.unit, *c.actors, *c.constraints)
            ),
        )
    )


def _context_values(
    contexts: tuple[ResearchContext, ...], field: str
) -> tuple[str, ...]:
    values = tuple(getattr(context, field) for context in contexts)
    flattened = tuple(
        item
        for value in values
        for item in (value if isinstance(value, tuple) else (value,))
    )
    return tuple(sorted(set(flattened)))


def _differences(graph: EvidenceGraph, first: Claim, second: Claim) -> list[dict]:
    left = tuple(c for c in graph.contexts if c.id in first.context_ids)
    right = tuple(c for c in graph.contexts if c.id in second.context_ids)
    return [
        {
            "field": field,
            "origin": _context_values(left, field),
            "candidate": _context_values(right, field),
        }
        for field in ("domain", "actors", "task", "unit", "constraints")
        if _context_values(left, field) != _context_values(right, field)
    ]


def _evidence_ids(graph: EvidenceGraph, claim: Claim) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                e.quote_id
                for relation in graph.relations
                for e in relation.evidence
                if e.claim_id == claim.id
            }
        )
    )


def _analogy(graph: EvidenceGraph, origin: Claim, candidate: Claim) -> dict | None:
    differences = _differences(graph, origin, candidate)
    if not differences:
        return None

    def normalize(value: str) -> str:
        return " ".join(value.casefold().split())

    mechanism = bool(
        origin.mechanism.strip()
        and normalize(origin.mechanism) == normalize(candidate.mechanism)
    )
    same_problem = origin.problem_id == candidate.problem_id
    left, right = set(map(normalize, origin.tags)), set(map(normalize, candidate.tags))
    shared = tuple(sorted(left.intersection(right)))
    tag_overlap = len(shared) / len(left.union(right)) if left or right else 0.0
    score = 0.5 * mechanism + 0.3 * same_problem + 0.2 * tag_overlap
    if not score:
        return None
    source_evidence, target_evidence = _evidence_ids(graph, origin), _evidence_ids(
        graph, candidate
    )
    recorded = tuple(
        relation
        for relation in graph.relations
        if relation.type == "analogous_to"
        and {relation.origin.id, relation.target.id} == {origin.id, candidate.id}
    )
    return {
        "claim_id": candidate.id,
        "text": candidate.text,
        "problem_id": candidate.problem_id,
        "context_ids": candidate.context_ids,
        "score": {
            "kind": "declared_metadata_overlap",
            "value": round(score, 6),
            "formula": "0.5 shared declared mechanism + 0.3 same problem ID + 0.2 tag Jaccard overlap",
        },
        "same_declared_mechanism": mechanism,
        "same_problem": same_problem,
        "shared_tags": shared,
        "context_differences": differences,
        "evidence": {
            "origin_quote_ids": source_evidence,
            "candidate_quote_ids": target_evidence,
            "available_for_both": bool(source_evidence and target_evidence),
        },
        "recorded_analogy_relations": [relation.to_dict() for relation in recorded],
        "semantic_status": "candidate_not_assessed",
        "next_step": "Read both source contexts and assess whether the mechanism transfers under the stated differences before recording or reviewing an analogy edge.",
    }


def search_graph(
    graph: EvidenceGraph,
    *,
    problem: str = "",
    context: str = "",
    query: str = "",
    analogous_to: str = "",
    limit: int = 20,
) -> dict:
    for name, value in (
        ("problem", problem),
        ("context", context),
        ("query", query),
        ("analogous_to", analogous_to),
    ):
        if not isinstance(value, str) or len(value) > (
            5000 if name == "query" else 200
        ):
            raise ValueError(name + " must be a bounded string")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Graph search limit must be an integer from 1 to 100")
    if problem and not any(p.id == problem for p in graph.problems):
        raise ValueError("Unknown problem ID")
    if context and not any(c.id == context for c in graph.contexts):
        raise ValueError("Unknown context ID")
    origin = next((claim for claim in graph.claims if claim.id == analogous_to), None)
    if analogous_to and origin is None:
        raise ValueError("Unknown analogy claim ID")
    tokens = _tokens(query)
    if query.strip() and not tokens:
        selected = ()
    else:
        selected = tuple(
            claim
            for claim in graph.claims
            if (not problem or claim.problem_id == problem)
            and (not context or context in claim.context_ids)
            and (not tokens or tokens.intersection(_tokens(_claim_text(graph, claim))))
        )
    results = []
    for claim in selected:
        overlap = (
            len(tokens.intersection(_tokens(_claim_text(graph, claim)))) / len(tokens)
            if tokens
            else 0.0
        )
        results.append(
            {
                **asdict(claim),
                "problem": next(
                    asdict(p) for p in graph.problems if p.id == claim.problem_id
                ),
                "contexts": [
                    asdict(c) for c in graph.contexts if c.id in claim.context_ids
                ],
                "score": {"kind": "query_token_overlap", "value": round(overlap, 6)},
                "relations": [
                    r.to_dict()
                    for r in graph.relations
                    if r.target.id == claim.id
                    or (r.origin.kind == "claim" and r.origin.id == claim.id)
                ],
                "semantic_status": "not_assessed_by_search",
            }
        )
    results.sort(key=lambda result: (-result["score"]["value"], result["id"]))
    analogies = []
    if origin is not None:
        for claim in selected:
            if claim.id != origin.id:
                candidate = _analogy(graph, origin, claim)
                if candidate is not None:
                    analogies.append(candidate)
    analogies.sort(
        key=lambda candidate: (-candidate["score"]["value"], candidate["claim_id"])
    )
    return {
        "query": {
            "problem": problem,
            "context": context,
            "text": query,
            "analogous_to": analogous_to,
            "limit": limit,
        },
        "claims": results[:limit],
        "matching_claims": len(results),
        "analogy_target": asdict(origin) if origin is not None else None,
        "analogy_candidates": analogies[:limit],
        "matching_analogy_candidates": len(analogies),
        "semantic_support": "not_assessed_by_search",
    }
