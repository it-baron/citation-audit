"""Create a synthetic, source-bound graph; never include private research data."""

import argparse
import json
from pathlib import Path

from citation_audit.graph_models import (
    Claim,
    Endpoint,
    Evidence,
    EvidenceGraph,
    Problem,
    Relation,
    ResearchContext,
)
from citation_audit.ingestion import index_bytes
from citation_audit.library import initialize_library
from citation_audit.store import Store


def create_demo(output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=False)
    library = output / "library"
    initialize_library(library)
    store = Store(library)
    texts = (
        "In this synthetic scenario, the review team records the evidence used to accept a simulated result.",
        "In this synthetic scenario, the operations group records the reasons used to close an illustrative case.",
    )
    evidence = []
    for number, text in enumerate(texts, 1):
        imported = index_bytes(
            store,
            f"synthetic-{number}.txt",
            text.encode(),
            title=f"Synthetic example {number}",
            authors="Example author",
            year="2026",
        )
        quote = store.search("", imported["document_id"], size=1).records[0]
        evidence.append(
            Evidence(
                f"claim-{number}",
                f"context-{number}",
                quote.id,
                imported["document_id"],
                quote.pdf_page or None,
                quote.sha256,
                quote.text,
                quote.locator,
            )
        )
    graph = EvidenceGraph(
        1,
        (
            Problem(
                "problem-traceability",
                "How does a group make its acceptance decisions inspectable?",
            ),
        ),
        (
            ResearchContext(
                "context-1",
                "simulated engineering",
                ("review team",),
                "accepting a simulated output",
                "team",
                ("illustrative data only",),
            ),
            ResearchContext(
                "context-2",
                "simulated operations",
                ("operations group",),
                "closing an illustrative case",
                "group",
                ("illustrative data only",),
            ),
        ),
        (
            Claim(
                "claim-1",
                texts[0],
                "problem-traceability",
                ("context-1",),
                "recording acceptance rationale",
                ("traceability", "collective review"),
            ),
            Claim(
                "claim-2",
                texts[1],
                "problem-traceability",
                ("context-2",),
                "recording acceptance rationale",
                ("traceability", "collective review"),
            ),
        ),
        (
            Relation(
                "edge-evidence-1",
                "supports",
                Endpoint("quote", evidence[0].quote_id),
                Endpoint("claim", "claim-1"),
                "The synthetic passage states the described recording action.",
                (evidence[0],),
                "proposed",
            ),
            Relation(
                "edge-evidence-2",
                "supports",
                Endpoint("quote", evidence[1].quote_id),
                Endpoint("claim", "claim-2"),
                "The synthetic passage states the described recording action.",
                (evidence[1],),
                "proposed",
            ),
            Relation(
                "edge-analogy",
                "analogous_to",
                Endpoint("claim", "claim-1"),
                Endpoint("claim", "claim-2"),
                "Both scenarios declare recording a decision rationale; transfer between their contexts remains to be assessed.",
                tuple(evidence),
                "proposed",
            ),
        ),
    )
    path = output / "evidence-graph.json"
    path.write_text(json.dumps(graph.to_dict(), indent=2) + "\n")
    (output / "policy.json").write_text('{"schema_version":1,"registry_data":"data"}\n')
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(create_demo(args.output))


if __name__ == "__main__":
    main()
