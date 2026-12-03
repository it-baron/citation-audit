"""Pure character-preserving quotation matching and lexical suggestions."""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

LIGATURES = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "st",
        "\ufb06": "st",
    }
)
WRAP = re.compile(r"(?<=[^\W\d_])-[ \t]*\r?\n[ \t]*(?=[^\W\d_])")
SPACE = re.compile(r"\s+")
WORD = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class PassageMatch:
    start: int
    end: int
    kind: Literal[
        "exact_match", "formatting_match", "closest_match", "lexical_candidate"
    ]
    similarity: float


@dataclass(frozen=True)
class TextChange:
    operation: str
    input: str
    source: str


def normalize_layout(text: str) -> str:
    """Only PDF ligatures, whitespace and explicitly hyphenated line wraps."""
    return SPACE.sub(" ", WRAP.sub("", text.translate(LIGATURES))).strip()


def normalize_spacing(text: str) -> str:
    """Preserve punctuation while folding whitespace and PDF ligatures."""
    return SPACE.sub(" ", text.translate(LIGATURES)).strip()


def _mapped_layout(
    text: str, unwrap: bool = True
) -> tuple[str, tuple[tuple[int, int], ...]]:
    removed = {
        position
        for span in WRAP.finditer(text)
        if unwrap
        for position in range(span.start(), span.end())
    }
    units = tuple(
        (character, i, i + 1)
        for i, original in enumerate(text)
        if i not in removed
        for character in original.translate(LIGATURES)
    )
    characters: list[str] = []
    offsets: list[tuple[int, int]] = []
    for character, start, end in units:
        if character.isspace():
            if characters and characters[-1] == " ":
                offsets[-1] = (offsets[-1][0], end)
            elif characters:
                characters.append(" ")
                offsets.append((start, end))
        else:
            characters.append(character)
            offsets.append((start, end))
    if characters and characters[-1] == " ":
        characters.pop()
        offsets.pop()
    return "".join(characters), tuple(offsets)


def _is_word(character: str) -> bool:
    return (
        character.isalnum()
        or character == "_"
        or unicodedata.category(character).startswith("M")
    )


def _word_boundaries(text: str, start: int, end: int) -> bool:
    return not (
        (start > 0 and _is_word(text[start]) and _is_word(text[start - 1]))
        or (end < len(text) and _is_word(text[end - 1]) and _is_word(text[end]))
    )


def _formatted_match(
    passage: str, needle: str, normalized: str, unwrap: bool
) -> PassageMatch | None:
    start = normalized.find(needle)
    offsets: tuple[tuple[int, int], ...] = ()
    while start >= 0:
        if not offsets:
            _, offsets = _mapped_layout(passage, unwrap)
        begin, end = offsets[start][0], offsets[start + len(needle) - 1][1]
        normalize = normalize_layout if unwrap else normalize_spacing
        if normalize(passage[begin:end]) == needle and _word_boundaries(
            passage, begin, end
        ):
            return PassageMatch(begin, end, "formatting_match", 1.0)
        start = normalized.find(needle, start + 1)
    return None


def find_match(
    passage: str, query: str, normalized_query: str = "", normalized_passage: str = ""
) -> PassageMatch | None:
    if not query.strip():
        return None
    start = passage.find(query)
    while start >= 0:
        if _word_boundaries(passage, start, start + len(query)):
            return PassageMatch(start, start + len(query), "exact_match", 1.0)
        start = passage.find(query, start + 1)
    if "-" in query:
        spacing_match = _formatted_match(
            passage, normalize_spacing(query), normalize_spacing(passage), False
        )
        if spacing_match:
            return spacing_match
    return _formatted_match(
        passage,
        normalized_query or normalize_layout(query),
        normalized_passage or normalize_layout(passage),
        True,
    )


def describe_changes(query: str, source: str) -> tuple[TextChange, ...]:
    if query == source:
        return ()
    return tuple(
        TextChange(operation, query[a:b], source[c:d])
        for operation, a, b, c, d in SequenceMatcher(
            None, query, source, autojunk=True
        ).get_opcodes()
        if operation != "equal"
    )


def _lexical_similarity(query: str, words: tuple[str, ...], candidate: str) -> float:
    candidate_words = tuple(match.group() for match in WORD.finditer(candidate))
    ordered = SequenceMatcher(None, words, candidate_words, autojunk=False).ratio()
    characters = SequenceMatcher(None, query, candidate, autojunk=True).quick_ratio()
    return 0.75 * ordered + 0.25 * characters


def closest_passage(
    passage: str, query: str, *, minimum_similarity: float = 0.45
) -> PassageMatch | None:
    """Choose a literal source window; score is lexical similarity, never truth."""
    query_words = tuple(
        match.group().casefold() for match in WORD.finditer(normalize_layout(query))
    )
    words = tuple(WORD.finditer(passage))
    if not query_words or not words:
        return None
    source_words = tuple(match.group().casefold() for match in words)
    if not set(query_words).intersection(source_words):
        return None
    windows = {
        (match.start(), match.end())
        for match in re.finditer(r"\S[\s\S]*?(?:[.!?](?=\s|$)|$)", passage)
    }
    # Token anchors recover a short quotation from a much longer paragraph.
    for block in SequenceMatcher(
        None, query_words, source_words, autojunk=False
    ).get_matching_blocks():
        if not block.size:
            continue
        start = max(0, block.b - block.a)
        for length in (len(query_words) - 1, len(query_words), len(query_words) + 1):
            end = min(len(words), start + max(1, length))
            end_offset = words[end - 1].end()
            if query.rstrip() and not query.rstrip()[-1].isalnum():
                punctuation = re.match(r"[^\w\s]+", passage[end_offset:])
                if punctuation:
                    end_offset += punctuation.end()
            windows.add((words[start].start(), end_offset))
    needle = normalize_layout(query).casefold()
    ranked = tuple(
        (
            _lexical_similarity(
                needle,
                query_words,
                normalize_layout(passage[start:end]).casefold(),
            ),
            start,
            end,
        )
        for start, end in windows
    )
    score, start, end = max(
        ranked, key=lambda item: (item[0], -(item[2] - item[1]), -item[1])
    )
    if score < minimum_similarity:
        return None
    return PassageMatch(start, end, "closest_match", round(score, 6))
