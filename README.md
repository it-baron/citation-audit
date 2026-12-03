# Citation Audit

A local quotation library with BM25 search, PDF previews, literal quotation checking, an MCP server, and a declarative DOCX audit CLI. The same policy runs locally and in GitHub Actions.

Each paragraph gets a report row with its location, cited sources, matching source passages, page locators, lexical scores, and character differences. Direct quotations have separate exact/formatting/mismatch verdicts. Paraphrases remain subject to semantic review: a similarity score is not a probability that a claim is supported.

[See a sample report](#sample-report-synthetic) with a quotation mismatch, source wording and lexical scores.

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

## Connect a library after plugin installation

The [Claude Code and Codex plugin](plugins/citation-audit/README.md) includes a setup skill. It offers two choices: connect an existing library or create a new empty library in an explicit folder. The folder can be outside a Git repository. Installation includes no research data and does not select the current working directory.

The same setup is available from the CLI:

```sh
citation-audit setup connect /absolute/existing-library
citation-audit setup create /absolute/new-library
citation-audit setup status
```

Use one of the first two commands, then inspect the status. Connect validates existing registries without changing or re-extracting them. For a custom registry layout, add `--policy /absolute/policy.json`. Create requires a new or empty destination. An ambiguous registry layout or failed connection leaves the previous selection intact.

The selection is saved in `~/.config/citation-audit/connection.json`. Both clients use it when running as the same local user. The plugin launches `citation-audit-mcp --configured`: before setup, its `get_library_connection` and `configure_library` tools remain available and library operations report `setup_required`. A successful selection takes effect in the running MCP server. The existing explicit `--root`/`--policy` launch remains supported.

This local selection does not upload data. A GitHub Actions runner needs its own accessible library, such as a private Git/LFS checkout. Configuring CI and committing or pushing source files are separate, explicit operations.

## Declare and run an audit

Copy [examples/policy.json](examples/policy.json) and adjust its severities and source mappings:

```sh
citation-audit check manuscript.docx --library ./library --policy policy.json --output reports/run-001.json
```

The command writes JSON and an adjacent HTML report. Existing reports are preserved: choose a new output filename for a new run. The `check` command's console output contains only status, not manuscript or source excerpts.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Report completed without error-level findings; review findings may remain |
| 1 | Report completed with error-level findings |
| 2 | Invalid policy, unreadable input or another operational failure |

Numbered citations such as `[1, PDF p. 3]` are resolved against the bibliography and the indexed sources. An explicit `source_overrides` mapping resolves metadata ambiguity without changing the manuscript. Printed page numbers require explicit `printed_page_maps`; an offset is never guessed. `expectations` can declare a direct quotation, its paragraph and its source when quotation punctuation alone is insufficient. Paraphrases receive lexical candidates and a separate review status.

The report includes input and policy hashes, source identity, source-byte checks, paragraph coverage, findings and matches. Every supported paragraph is represented, including table paragraphs. Unsupported document content is reported. JSON is the source of the HTML presentation.

Scoring is separated into citation coverage, locator coverage, literal quote outcomes and lexical similarity. Candidate retrieval uses BM25; ordering then uses the existing lexical matcher (75% ordered word-sequence similarity, 25% character similarity). There is no aggregate scientific-correctness score. Matching is against individual indexed passages: a quotation spanning extraction boundaries may need manual review. Unquoted prose is never marked scientifically verified by text overlap alone.

## Context for an LLM

After locating a quotation, retrieve the actual evidence around it:

```sh
citation-audit context QUOTE_ID --library ./library --surrounding 2 --output evidence/quote-context.json
```

Without `--output`, the context command prints its JSON packet for a consuming tool. An optional `--policy` selects the same registry directory as the document audit. MCP exposes `get_quote_context(quote_id, surrounding=2)`; HTTP exposes `/api/quotes/{id}/context`.

The packet contains the literal passage, preceding/following passages in source order, bibliography, page locators, source access links, provenance and source-byte checks. Ambiguous or changed sources are explicit outcomes. A surrounding window is not the whole source: use the existing document/search tools for methods, results and qualifications elsewhere in the paper.

Follow [the source-grounded review procedure](docs/llm-review.md) to assess whether the evidence supports an assertion. It distinguishes supported, partly supported, contradicted and insufficient evidence; it does not turn a retrieval score into scientific confidence.

## Problem and context evidence graphs

Declare problems, research contexts, claims and evidence-backed relations in `evidence-graph.json`. Relations are `supports`, `qualifies`, `contradicts` and `analogous_to`. Every relation includes literal indexed evidence, source/version/page identity, a rationale and a proposed/reviewed status. Reviewed status records an assessment; validation checks its structure and provenance, not its scientific truth.

```sh
citation-audit graph validate evidence-graph.json --library ./library --policy policy.json --output reports/graph-check.json
citation-audit graph search evidence-graph.json --library ./library --policy policy.json --problem problem-id --query 'shared checking' --output reports/graph-search.json
citation-audit graph search evidence-graph.json --library ./library --policy policy.json --analogous-to claim-id --output reports/analogies.json
```

Search scopes results by declared problem and context. Analogy suggestions expose the shared problem/mechanism and differing contexts; they are candidates for the LLM's source-grounded assessment. New manifest versions and reports use new paths so that earlier judgments remain inspectable. The graph does not call an external model or infer semantic approval from tag overlap.

MCP exposes `search_evidence_graph` with a graph path relative to the library, optional problem/context/query filters, and `analogous_to` for candidate discovery.

The [JSON Schema](schemas/evidence-graph.schema.json) defines the manifest. Run `python examples/create_graph_demo.py --output /tmp/citation-graph` to create a self-contained synthetic library, policy and graph, then validate that graph with the CLI. This example contains no real research records.

## GitHub Action

Install [Citation Audit from GitHub Marketplace](https://github.com/marketplace/actions/citation-audit) by adding its `uses` step after checking out the repository containing the manuscript and library. For libraries stored in Git LFS, configure checkout with `lfs: true`. Pin a reviewed release commit for reproducible builds.

After selecting a library with `citation-audit setup`, prepare a private GitHub repository with the same command a plugin agent can run:

```sh
citation-audit github setup --repository /absolute/research-repo --document docs/proposal.docx
```

The repository must already exist locally and on GitHub. Install Git LFS and authenticate `gh` first. Repeat `--document` for multiple manuscripts. The command checks the GitHub repository's visibility, prepares a relative-path policy and an observe-mode workflow pinned to the installed release, and configures LFS for the registered SQLite databases and PDF sources. Checkout downloads LFS objects before the audit runs.

If the library is outside the repository, setup creates a portable snapshot under `citation-library` (or `--destination RELDIR`). It copies registered sources and consistent SQLite backups, preserving the original library. On success, the local plugin connection switches to this repository copy, so later imports update the library that CI will use. This is a one-time transfer, with no background synchronization.

Existing conflicting files or custom LFS hooks are reported for resolution. The command leaves the Git index unchanged and prints the exact paths and next Git commands. Review and commit those paths, then push: the LFS pre-push hook uploads tracked objects. Installing a Marketplace plugin or running local setup alone does not upload documents. Keep source access rights and repository visibility appropriate for your library.

After importing more sources into the repository library, run the same setup command again before committing. It extends LFS coverage and records a new library manifest while preserving earlier manifests. Existing policies and workflows are retained; changed audit settings need explicit reconciliation.

For a manually configured workflow, use:

```yaml
- uses: it-baron/citation-audit@v0.2.0
  with:
    document: manuscript.docx
    library: library
    policy: policy.json
    graph: evidence-graph.json
    output: reports/citation-audit.json
    mode: observe
```

The optional `graph` input also validates the graph and its quoted evidence in the same job. `observe` records citation/graph errors without blocking the job; operational errors still fail. After reviewing findings, select `enforce` to make error-level findings fail the step. The action exposes the combined exit code. Upload `reports/*.json` and `reports/*.html` in an `if: always()` artifact step so that failed audits remain inspectable.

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

## Sample report (synthetic)

This is actual output from the released v0.1.0 CLI running the bad document generated above. The source text, author and DOI are invented demonstration data.

**Result: `fail` (exit code 1).** All 4 paragraphs were reported: 1 reference, 1 direct quotation, 1 error, 0 warnings and 0 review findings.

| Report field | Actual result |
| --- | --- |
| Paragraph | 2, `word/document.xml / document/body[1]/p[2]` |
| Quotation verdict | `no_exact_match` |
| Error | `direct_quote_mismatch` |
| Closest quotation alternative | 92.1% lexical similarity (`0.920528`) |
| Whole-paragraph candidate | 91.5% lexical similarity (`0.914523`) |
| Candidate source locator | PDF page 1; block 1 |
| Manuscript citation | `[1, PDF p. 9]` |

The report's character difference deletes ` do not` from the submitted quotation to recover the literal source:

```diff
- Shared checking routines do not make the evidence available to every participant.
+ Shared checking routines make the evidence available to every participant.
```

The high lexical score does not make the quotation exact. This run reports the wording mismatch; it does not emit a separate page-mismatch finding because no exact quotation matched. The candidate's PDF page remains available for review. The imported source is labelled machine-extracted (`registry_verified: false`), and semantic support is not assessed.

Read the complete [JSON report](docs/examples/report-v1/bad-report.json), or download the [HTML report](docs/examples/report-v1/bad-report.html) and open it locally. Both files are the unmodified CLI output.

## Development

```sh
python -m pip install .
python -m unittest discover -s tests -v
node --test citation_audit/static/test-quote-copy.mjs citation_audit/static/test-pdf-highlight.mjs
```

See [AGENTS.md](AGENTS.md) and [REQUIREMENTS.md](REQUIREMENTS.md). Database initialization uses versioned migrations. The package keeps original source files and append-only registries intact.

## License

Authored code: [MIT](LICENSE). Vendored HTMX and PDF.js assets retain their upstream license and provenance files, including font, CMap and WASM notices. Those third-party assets remain under their respective licenses.
