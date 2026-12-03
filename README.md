# Citation Audit

A local quotation library with BM25 search, PDF previews, literal quotation checking, an MCP server, and a declarative DOCX audit CLI. The same policy runs locally and in GitHub Actions.

Each paragraph gets a report row with its location, cited sources, matching source passages, page locators, lexical scores, and character differences. Direct quotations have separate exact/formatting/mismatch verdicts. Paraphrases remain subject to semantic review: a similarity score is not a probability that a claim is supported.

## Install

Python 3.11 or later on Linux or macOS:

```sh
python -m pip install git+https://github.com/it-baron/citation-audit.git
```

PDF imports require Poppler's `pdftotext` (`brew install poppler` or `apt-get install poppler-utils`). Auditing an existing library does not extract the sources again. No model API, account or API key is required.

## Start a library

```sh
citation-audit init ./library
citation-audit import paper.pdf --library ./library --title 'Paper title' --authors 'Authors' --year 2026 --doi '10.1234/example'
citation-audit-viewer --root ./library --port 8765
```

Open `http://127.0.0.1:8765` for search, bibliography, document contents, PDF highlights, uploads and quote verification. The HTTP API is described at `/openapi.json`. The viewer binds to loopback; it is intended for a local library.

Imports preserve original bytes, deduplicate by SHA-256 and append machine-extracted passages to a separate index. Machine extraction is not verified transcription. Empty, encrypted or scanned sources that cannot be read produce an explicit error. Source data is not included in this repository.

For an MCP client, configure a stdio server with command `citation-audit-mcp` and arguments `--root`, followed by the library directory. Run `python -m citation_audit.mcp_server --root ./library` without the installed executable if preferred. Existing search, document, bibliography, upload, quotation and reference-audit tools use the same local library.

## Declare and run an audit

Copy [examples/policy.json](examples/policy.json) and adjust its severities and source mappings:

```sh
citation-audit check manuscript.docx --library ./library --policy policy.json --output reports/run-001.json
```

The command writes JSON and an adjacent HTML report. Existing reports are preserved: choose a new output filename for a new run. Console output contains only status, not manuscript or source excerpts.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Report completed without error-level findings; review findings may remain |
| 1 | Report completed with error-level findings |
| 2 | Invalid policy, unreadable input or another operational failure |

Numbered citations such as `[1, PDF p. 3]` are resolved against the bibliography and the indexed sources. An explicit `source_overrides` mapping resolves metadata ambiguity without changing the manuscript. Printed page numbers require explicit `printed_page_maps`; an offset is never guessed. `expectations` can declare a direct quotation, its paragraph and its source when quotation punctuation alone is insufficient. Paraphrases receive lexical candidates and a separate review status.

The report includes input and policy hashes, source identity, source-byte checks, paragraph coverage, findings and matches. Every supported paragraph is represented, including table paragraphs. Unsupported document content is reported. JSON is the source of the HTML presentation.

Scoring is separated into citation coverage, locator coverage, literal quote outcomes and lexical similarity. Candidate retrieval uses BM25; ordering then uses the existing lexical matcher (75% ordered word-sequence similarity, 25% character similarity). There is no aggregate scientific-correctness score. Matching is against individual indexed passages: a quotation spanning extraction boundaries may need manual review. Unquoted prose is never marked scientifically verified by text overlap alone.

## GitHub Action

Use the action after checking out the repository containing the manuscript and local library. Pin a reviewed release commit for reproducible builds.

```yaml
- uses: it-baron/citation-audit@v0.1.0
  with:
    document: manuscript.docx
    library: library
    policy: policy.json
    output: reports/citation-audit.json
    mode: observe
```

`observe` records citation errors without blocking the job; operational errors still fail. After reviewing findings, select `enforce` to make error-level findings fail the step. The action exposes the CLI's `exit-code` output. Upload `reports/*.json` and `reports/*.html` in an `if: always()` artifact step so that failed audits remain inspectable.

Reports contain manuscript and source passages. Keep reports and libraries within the appropriate repository's access boundary. The action runs in the caller's job; it does not send documents to the tool's repository or an external model.

For an agent's document assembly, invoke the CLI after saving the DOCX and before delivering or publishing it. Use the same policy in CI. A generic model hook cannot substitute for checking the actual saved artifact.

## Reproduce the synthetic example

```sh
python examples/create_demo.py /tmp/citation-demo
citation-audit init /tmp/citation-library
citation-audit import /tmp/citation-demo/source.pdf --library /tmp/citation-library --title 'A synthetic study of shared checks' --authors 'Example Researcher' --year 2026 --doi '10.1234/citation-audit-demo'
citation-audit check /tmp/citation-demo/good.docx --library /tmp/citation-library --policy examples/policy.json --output /tmp/citation-demo/good-report.json
citation-audit check /tmp/citation-demo/bad.docx --library /tmp/citation-library --policy examples/policy.json --output /tmp/citation-demo/bad-report.json
```

The good document contains the synthetic source's words. The bad document inserts a negation and cites the wrong PDF page. The latter must return exit code 1, even if a candidate has a high lexical score. These examples are invented and make no empirical research claims.

## Development

```sh
python -m pip install .
python -m unittest discover -s tests -v
node --test citation_audit/static/test-quote-copy.mjs citation_audit/static/test-pdf-highlight.mjs
```

See [AGENTS.md](AGENTS.md) and [REQUIREMENTS.md](REQUIREMENTS.md). Database initialization uses versioned migrations. The package keeps original source files and append-only registries intact.

## License

Authored code: [MIT](LICENSE). Vendored HTMX and PDF.js assets retain their upstream license and provenance files, including font, CMap and WASM notices. Those third-party assets remain under their respective licenses.
