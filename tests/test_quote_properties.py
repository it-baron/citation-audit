"""Deterministic generated-case invariants for literal quotation spans."""

import random
import unittest

from citation_audit.quote_matching import closest_passage, find_match, normalize_layout


class QuotePropertyTests(unittest.TestCase):
    def test_normalization_is_idempotent_and_matches_retain_literal_spans(self):
        # REQ-001: Generated Unicode/layout combinations cannot invent text.
        rng = random.Random(372)
        tokens = (
            "checking",
            "fi",
            "\ufb01",
            "\ufb03",
            "caf\u00e9",
            "cafe\u0301",
            "not",
            "AI",
            "-",
            ".",
            "'",
            " ",
            "\t",
            "\n",
            "\r\n",
        )
        for case in range(500):
            source = "".join(rng.choices(tokens, k=rng.randrange(2, 25)))
            normalized = normalize_layout(source)
            self.assertEqual(normalize_layout(normalized), normalized, case)
            start = rng.randrange(len(source))
            end = rng.randrange(start + 1, len(source) + 1)
            for query in (source[start:end], normalize_layout(source[start:end])):
                found = find_match(source, query)
                if found is None:
                    continue
                self.assertGreaterEqual(found.start, 0, case)
                self.assertLessEqual(found.end, len(source), case)
                self.assertGreater(found.end, found.start, case)
                literal = source[found.start : found.end]
                if found.kind == "exact_match":
                    self.assertEqual(literal, query, case)
                else:
                    self.assertEqual(
                        normalize_layout(literal), normalize_layout(query), case
                    )

    def test_replacements_are_source_substrings_even_after_word_changes(self):
        # REQ-001: Lexical alternatives preserve original bytes and context.
        source = "Never accept unchecked outputs. Teams preserve the evidence for later verification."
        for replacement in (
            "discard",
            "never preserve",
            "PRESERVE",
            "preserbe",
            "preserve!",
            "",
            "\u00e9valuate",
        ):
            query = "Teams " + replacement + " the evidence for later verification."
            found = closest_passage(source, query)
            self.assertIsNotNone(found)
            self.assertLessEqual(found.similarity, 1)
            self.assertGreaterEqual(found.similarity, 0)
            self.assertIn(source[found.start : found.end], source)
            self.assertEqual(found.kind, "closest_match")


if __name__ == "__main__":
    unittest.main()
