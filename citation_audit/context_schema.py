"""OpenAPI schema for contextual source evidence."""


def context_schema() -> dict[str, object]:
    text = {"type": "string"}
    flag = {"type": "boolean"}
    number = {"type": "integer", "minimum": 0}
    passage = {
        "type": "object",
        "required": [
            "quote_id",
            "text",
            "source_ids",
            "citation",
            "url",
            "locator",
            "pdf_page",
            "sha256",
            "verification",
            "registry_verified",
        ],
        "properties": {
            **{
                name: text
                for name in (
                    "quote_id",
                    "text",
                    "citation",
                    "url",
                    "locator",
                    "sha256",
                    "verification",
                )
            },
            "source_ids": {"type": "array", "items": text},
            "pdf_page": number,
            "registry_verified": flag,
        },
    }
    source = {
        "type": ["object", "null"],
        "properties": {
            **{
                name: text
                for name in (
                    "id",
                    "title",
                    "citation",
                    "url",
                    "doi",
                    "source_path",
                    "recorded_sha256",
                    "actual_sha256",
                    "file_url",
                    "pdf_url",
                    "verification",
                )
            },
            "file_status": {
                "type": "string",
                "enum": [
                    "verified",
                    "missing",
                    "outside_library",
                    "unsupported_file",
                    "unrecorded_hash",
                    "hash_mismatch",
                ],
            },
            "source_hash_matches": flag,
            "passage_hash_matches": flag,
        },
    }
    return {
        "type": "object",
        "required": [
            "status",
            "selected",
            "source",
            "source_candidates",
            "unresolved_source_ids",
            "preceding",
            "following",
            "coverage",
            "next_steps",
            "limits",
        ],
        "properties": {
            "status": {
                "type": "string",
                "enum": [
                    "ready",
                    "source_ambiguous",
                    "source_unresolved",
                    "source_unverified",
                ],
            },
            "selected": passage,
            "source": source,
            "source_candidates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        name: text for name in ("id", "title", "citation", "url")
                    },
                },
            },
            "unresolved_source_ids": {"type": "array", "items": text},
            "preceding": {"type": "array", "items": passage, "maxItems": 10},
            "following": {"type": "array", "items": passage, "maxItems": 10},
            "coverage": {
                "type": "object",
                "properties": {
                    **{
                        name: number
                        for name in (
                            "requested_surrounding",
                            "indexed_passages",
                            "excluded_passages",
                            "selected_position",
                        )
                    },
                    **{
                        name: flag
                        for name in (
                            "has_more_before",
                            "has_more_after",
                            "window_limited",
                            "window_retrieved",
                            "text_truncated",
                        )
                    },
                    "full_source_coverage": {"const": "unknown"},
                    "order_basis": text,
                },
            },
            "next_steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "tool": text,
                        "arguments": {"type": "object"},
                        "purpose": text,
                    },
                },
            },
            "limits": {"type": "array", "items": text},
        },
    }
