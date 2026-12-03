"""Wire schema for quotation comparison results."""


def verification_schema() -> dict:
    text = {"type": "string"}
    candidate = {
        "type": "object",
        "required": [
            "quote_id",
            "source_id",
            "exact_quote",
            "passage_text",
            "locator",
            "verification",
            "registry_verified",
            "match_kind",
            "similarity",
            "diff",
        ],
        "properties": {
            name: text
            for name in (
                "quote_id",
                "source_id",
                "exact_quote",
                "passage_text",
                "citation",
                "url",
                "locator",
                "sha256",
                "verification",
                "match_kind",
            )
        },
    }
    candidate["properties"].update(
        {
            "pdf_page": {"type": "integer", "minimum": 0},
            "pdf_url": {"type": ["string", "null"]},
            "registry_verified": {"type": "boolean"},
            "similarity": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "Lexical similarity only, not confidence in accuracy or meaning.",
            },
            "diff": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["operation", "input", "source"],
                    "properties": {
                        name: text for name in ("operation", "input", "source")
                    },
                },
            },
        }
    )
    return {
        "type": "object",
        "required": [
            "verdict",
            "input_text",
            "message",
            "matches",
            "alternatives",
            "match_count",
            "source_selection_required",
            "scope",
        ],
        "properties": {
            "verdict": {
                "type": "string",
                "enum": [
                    "exact_match",
                    "formatting_match",
                    "no_exact_match",
                    "not_found",
                ],
            },
            "input_text": text,
            "message": text,
            "scope": text,
            "matches": {"type": "array", "items": candidate},
            "alternatives": {"type": "array", "items": candidate},
            "match_count": {"type": "integer", "minimum": 0},
            "source_selection_required": {"type": "boolean"},
        },
    }
