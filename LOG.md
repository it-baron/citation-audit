# Change log

## 0.1.0

Extracted a portable local quotation library, HTTP/OpenAPI viewer and MCP server with generic initialization and append-only source imports. Added a declarative whole-document audit CLI, per-paragraph source candidates, lexical scores, character differences, JSON/HTML reports and a reusable GitHub Action. Preserved literal quote verification separately from paraphrase review and source provenance.

Exported only authored code, synthetic tests/examples and licensed third-party static assets into a fresh repository. Removed private paths, research data, saved-proposal shortcuts and prior history. Release checks are documented in docs/verification.md.

Release candidate validation: 98 Python tests, 7 JavaScript tests, configured Ruff 0.17.6 and strict mypy on new CLI/library/migration entrypoints passed. Independent review verified the exact wheel, 234 packaged files, all integrity records and 14 license notices; no private data or identifiers were present. Synthetic negation/DOI/page/input regressions cover the defects found during review. Original third-party license whitespace is intentionally preserved. Candidate wheel SHA256: ceec614f8fafa41d46a5f4cd2443e03c623a99c79752827799282f143a201e5b.
