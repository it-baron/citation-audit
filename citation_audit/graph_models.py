"""Immutable declarative research graph and strict JSON input boundary."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

RelationKind = Literal["supports", "qualifies", "contradicts", "analogous_to"]
ReviewStatus = Literal["proposed", "reviewed"]
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9._:-]{0,199}")


@dataclass(frozen=True)
class Problem:
    id: str
    question: str


@dataclass(frozen=True)
class ResearchContext:
    id: str
    domain: str
    actors: tuple[str, ...]
    task: str
    unit: str
    constraints: tuple[str, ...]


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    problem_id: str
    context_ids: tuple[str, ...]
    mechanism: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class Endpoint:
    kind: str
    id: str


@dataclass(frozen=True)
class Evidence:
    claim_id: str
    context_id: str
    quote_id: str
    source_id: str
    pdf_page: int | None
    sha256: str
    text: str
    locator: str = ""


@dataclass(frozen=True)
class Relation:
    id: str
    type: str
    origin: Endpoint
    target: Endpoint
    rationale: str
    evidence: tuple[Evidence, ...]
    status: str
    review_note: str = ""

    def to_dict(self) -> dict:
        value = asdict(self)
        value["from"] = value.pop("origin")
        value["to"] = value.pop("target")
        return value


@dataclass(frozen=True)
class EvidenceGraph:
    schema_version: int
    problems: tuple[Problem, ...]
    contexts: tuple[ResearchContext, ...]
    claims: tuple[Claim, ...]
    relations: tuple[Relation, ...]

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "problems": [asdict(item) for item in self.problems],
            "contexts": [asdict(item) for item in self.contexts],
            "claims": [asdict(item) for item in self.claims],
            "relations": [item.to_dict() for item in self.relations],
        }

    @property
    def sha256(self) -> str:
        value = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(value.encode()).hexdigest()


def _object(raw: object, required: set[str], optional: set[str], name: str) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(name + " must be an object")
    if required - set(raw):
        raise ValueError(
            name + " missing fields: " + ", ".join(sorted(required - set(raw)))
        )
    if set(raw) - required - optional:
        raise ValueError(
            name
            + " has unknown fields: "
            + ", ".join(sorted(set(raw) - required - optional))
        )
    return raw


def _text(raw: object, name: str, maximum: int = 10000, empty: bool = False) -> str:
    if (
        not isinstance(raw, str)
        or len(raw) > maximum
        or (not empty and not raw.strip())
    ):
        raise ValueError(
            name + " must be a nonblank string within " + str(maximum) + " characters"
        )
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(name + " must contain valid Unicode") from error
    return raw


def _id(raw: object, name: str) -> str:
    value = _text(raw, name, 200)
    if not IDENTIFIER.fullmatch(value):
        raise ValueError(name + " must be an identifier beginning with a letter")
    return value


def _list(raw: object, name: str) -> list:
    if not isinstance(raw, list) or len(raw) > 10000:
        raise ValueError(name + " must be a list of at most 10000 items")
    return raw


def _strings(raw: object, name: str, identifiers: bool = False) -> tuple[str, ...]:
    parser = _id if identifiers else _text
    return tuple(parser(value, name) for value in _list(raw, name))


def _problem(raw: object) -> Problem:
    item = _object(raw, {"id", "question"}, set(), "Problem")
    return Problem(_id(item["id"], "problem.id"), _text(item["question"], "question"))


def _context(raw: object) -> ResearchContext:
    item = _object(
        raw, {"id", "domain", "actors", "task", "unit", "constraints"}, set(), "Context"
    )
    return ResearchContext(
        _id(item["id"], "context.id"),
        _text(item["domain"], "domain"),
        _strings(item["actors"], "actors"),
        _text(item["task"], "task"),
        _text(item["unit"], "unit"),
        _strings(item["constraints"], "constraints"),
    )


def _claim(raw: object) -> Claim:
    item = _object(
        raw, {"id", "text", "problem_id", "context_ids"}, {"mechanism", "tags"}, "Claim"
    )
    return Claim(
        _id(item["id"], "claim.id"),
        _text(item["text"], "claim.text"),
        _id(item["problem_id"], "problem_id"),
        _strings(item["context_ids"], "context_ids", True),
        _text(item.get("mechanism", ""), "mechanism", empty=True),
        _strings(item.get("tags", []), "tags"),
    )


def _endpoint(raw: object) -> Endpoint:
    item = _object(raw, {"kind", "id"}, set(), "Endpoint")
    if item["kind"] not in ("claim", "quote"):
        raise ValueError("Endpoint kind must be claim or quote")
    return Endpoint(item["kind"], _id(item["id"], "endpoint.id"))


def _evidence(raw: object) -> Evidence:
    item = _object(
        raw,
        {
            "claim_id",
            "context_id",
            "quote_id",
            "source_id",
            "pdf_page",
            "sha256",
            "text",
        },
        {"locator"},
        "Evidence",
    )
    page = item["pdf_page"]
    if page is not None and (type(page) is not int or not 1 <= page <= 100000):
        raise ValueError("Evidence pdf_page must be a positive integer or null")
    sha = _text(item["sha256"], "sha256", 64)
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError(
            "Evidence sha256 must contain 64 lowercase hexadecimal characters"
        )
    return Evidence(
        _id(item["claim_id"], "claim_id"),
        _id(item["context_id"], "context_id"),
        _id(item["quote_id"], "quote_id"),
        _id(item["source_id"], "source_id"),
        page,
        sha,
        _text(item["text"], "evidence.text", 100000),
        _text(item.get("locator", ""), "locator", empty=True),
    )


def _relation(raw: object) -> Relation:
    item = _object(
        raw,
        {"id", "type", "from", "to", "rationale", "evidence", "status"},
        {"review_note"},
        "Relation",
    )
    if item["type"] not in ("supports", "qualifies", "contradicts", "analogous_to"):
        raise ValueError("Unknown relation type")
    if item["status"] not in ("proposed", "reviewed"):
        raise ValueError("Relation status must be proposed or reviewed")
    return Relation(
        _id(item["id"], "relation.id"),
        item["type"],
        _endpoint(item["from"]),
        _endpoint(item["to"]),
        _text(item["rationale"], "rationale"),
        tuple(_evidence(value) for value in _list(item["evidence"], "evidence")),
        item["status"],
        _text(item.get("review_note", ""), "review_note", empty=True),
    )


def parse_graph(raw: object) -> EvidenceGraph:
    item = _object(
        raw,
        {"schema_version", "problems", "contexts", "claims", "relations"},
        set(),
        "Graph",
    )
    if type(item["schema_version"]) is not int or item["schema_version"] != 1:
        raise ValueError("Unsupported evidence graph schema_version")
    return EvidenceGraph(
        1,
        tuple(_problem(v) for v in _list(item["problems"], "problems")),
        tuple(_context(v) for v in _list(item["contexts"], "contexts")),
        tuple(_claim(v) for v in _list(item["claims"], "claims")),
        tuple(_relation(v) for v in _list(item["relations"], "relations")),
    )


def read_graph(path: Path) -> EvidenceGraph:
    if path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("Evidence graph exceeds 5 MiB")
    return parse_graph(json.loads(path.read_text(encoding="utf-8")))
