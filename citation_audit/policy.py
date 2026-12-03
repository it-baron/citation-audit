"""Strict declarative audit policy; all parsing happens at the JSON boundary."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

Severity = Literal["error", "warning", "review", "ignore"]
DEFAULT_RULES = (
    ("undefined_reference", "error"),
    ("duplicate_reference", "error"),
    ("missing_source", "error"),
    ("ambiguous_source", "error"),
    ("source_hash_mismatch", "error"),
    ("source_identity_mismatch", "error"),
    ("expectation_missing", "error"),
    ("missing_locator", "warning"),
    ("direct_quote_mismatch", "error"),
    ("pdf_page_mismatch", "error"),
    ("unparsed_citation", "error"),
    ("uncited_paragraph", "review"),
    ("unsupported_content", "review"),
    ("locator_unchecked", "review"),
    ("unverified_transcription", "review"),
)


@dataclass(frozen=True)
class Expectation:
    paragraph: int
    text: str
    reference: int
    pdf_pages: tuple[int, ...] = ()


@dataclass(frozen=True)
class Policy:
    schema_version: int = 1
    registry_data: str = "data"
    citation_style: str = "numbered"
    top_matches: int = 3
    allow_formatting_matches: bool = True
    rules: tuple[tuple[str, str], ...] = DEFAULT_RULES
    source_overrides: tuple[tuple[int, str], ...] = ()
    printed_page_maps: tuple[tuple[int, tuple[tuple[int, int], ...]], ...] = ()
    expectations: tuple[Expectation, ...] = ()

    def severity(self, code: str) -> str:
        return next((value for name, value in self.rules if name == code), "error")

    def source_for(self, number: int) -> str:
        return next(
            (value for key, value in self.source_overrides if key == number), ""
        )

    def pdf_for(self, number: int, printed: int) -> int:
        pages = next((p for key, p in self.printed_page_maps if key == number), ())
        return next((pdf for page, pdf in pages if page == printed), 0)

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "registry_data": self.registry_data,
            "citation_style": self.citation_style,
            "top_matches": self.top_matches,
            "allow_formatting_matches": self.allow_formatting_matches,
            "rules": dict(self.rules),
            "source_overrides": {str(k): v for k, v in self.source_overrides},
            "printed_page_maps": {
                str(k): {str(p): v for p, v in pages}
                for k, pages in self.printed_page_maps
            },
            "expectations": [
                {
                    "paragraph": e.paragraph,
                    "text": e.text,
                    "reference": e.reference,
                    "pdf_pages": list(e.pdf_pages),
                }
                for e in self.expectations
            ],
        }

    @property
    def sha256(self) -> str:
        encoded = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode()).hexdigest()


def _object(raw: object, name: str) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(name + " must be an object")
    return raw


def _integer(raw: object, name: str, maximum: int = 100000) -> int:
    if type(raw) is not int or not 1 <= raw <= maximum:
        raise ValueError(name + " must be a positive integer <= " + str(maximum))
    return raw


def _number_key(raw: object, name: str) -> int:
    if not isinstance(raw, str) or not raw.isdigit() or str(int(raw)) != raw:
        raise ValueError(name + " keys must be canonical positive integers")
    return _integer(int(raw), name)


def parse_policy(raw: object) -> Policy:
    value = _object(raw, "Policy")
    allowed = set(Policy().to_dict())
    if set(value) - allowed:
        raise ValueError(
            "Unknown policy fields: " + ", ".join(sorted(set(value) - allowed))
        )
    if (
        type(value.get("schema_version", 1)) is not int
        or value.get("schema_version", 1) != 1
    ):
        raise ValueError("Unsupported policy schema_version")
    registry = value.get("registry_data", "data")
    if (
        not isinstance(registry, str)
        or not registry
        or "\\" in registry
        or PurePosixPath(registry).is_absolute()
        or any(part in ("", ".", "..") for part in registry.split("/"))
    ):
        raise ValueError("registry_data must be a safe relative library path")
    if value.get("citation_style", "numbered") != "numbered":
        raise ValueError("Only numbered citation_style is supported")
    count = _integer(value.get("top_matches", 3), "top_matches", 10)
    formatting = value.get("allow_formatting_matches", True)
    if type(formatting) is not bool:
        raise ValueError("allow_formatting_matches must be boolean")
    incoming_rules = _object(value.get("rules", {}), "rules")
    known_rules = dict(DEFAULT_RULES)
    if set(incoming_rules) - set(known_rules):
        raise ValueError("Unknown audit rule")
    for key, severity in incoming_rules.items():
        if severity not in ("error", "warning", "review", "ignore"):
            raise ValueError("Invalid rule severity: " + key)
        known_rules[key] = severity
    overrides = []
    for key, source in _object(
        value.get("source_overrides", {}), "source_overrides"
    ).items():
        if not isinstance(source, str) or not source.strip() or len(source) > 500:
            raise ValueError("Source overrides must be nonempty identifiers")
        overrides.append((_number_key(key, "source_overrides"), source))
    page_maps = []
    for key, pages in _object(
        value.get("printed_page_maps", {}), "printed_page_maps"
    ).items():
        pairs = tuple(
            sorted(
                (_number_key(page, "printed_page_maps"), _integer(pdf, "PDF page"))
                for page, pdf in _object(pages, "printed page mapping").items()
            )
        )
        page_maps.append((_number_key(key, "printed_page_maps"), pairs))
    expectations_raw = value.get("expectations", [])
    if not isinstance(expectations_raw, list):
        raise ValueError("expectations must be a list")
    expectations = []
    for entry in expectations_raw:
        item = _object(entry, "Expectation")
        if set(item) - {"paragraph", "text", "reference", "pdf_pages"}:
            raise ValueError("Unknown expectation field")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 5000:
            raise ValueError("Expectation text must contain 1 to 5000 characters")
        pages = item.get("pdf_pages", [])
        if not isinstance(pages, list):
            raise ValueError("pdf_pages must be a list")
        expectations.append(
            Expectation(
                _integer(item.get("paragraph"), "paragraph"),
                text,
                _integer(item.get("reference"), "reference"),
                tuple(sorted(set(_integer(page, "PDF page") for page in pages))),
            )
        )
    return Policy(
        1,
        registry,
        "numbered",
        count,
        formatting,
        tuple(sorted(known_rules.items())),
        tuple(sorted(overrides)),
        tuple(sorted(page_maps)),
        tuple(expectations),
    )


def read_policy(path: Path) -> Policy:
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("Policy exceeds 1 MiB")
    return parse_policy(json.loads(path.read_text(encoding="utf-8")))
