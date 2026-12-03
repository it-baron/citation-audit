# Release verification

The release is tested against generated sources and manuscripts. No production library, manuscript, reading journal or previous repository history is included.

## Executed flows

- Initialize an empty library; import a PDF; search; deduplicate; preserve source bytes and append-only rows.
- Serve the HTTP viewer and OpenAPI; read bibliography/document pages and PDF byte ranges; verify quote input through HTTP and MCP.
- Run the real CLI against a correct direct quotation, a changed negation, a wrong page, invalid input and an existing report path.
- Audit table paragraphs, headers, footers, footnotes, text boxes, malformed documents, ambiguous/missing/conflicting source identity and source-byte changes.
- Keep low lexical candidates visible without relaxing direct quotation verdicts; preserve explicit review outcomes for incomplete page matching.
- Build and install the wheel in a separate environment and inspect its contents and license notices before publication.

The JSON/HTML report and the exit code are tested independently. The public workflow also drives the composite action and checks that an invalid synthetic quotation returns exit code 1.

## Code graph and test reachability

Wingbox `quick`, `analyze`, `impact`, `usages` and `find_callers` were used to inspect the existing modules, query dependents before portability edits and select tests. New files initially returned `no-match`; their dependencies were checked again after graph creation. The first impact query for `audit_models.py` occurred after its creation, an explicit process miss. Graph reachability is supplemented by actual subprocess tests for the CLI and MCP.

| Change boundary | Dependents exercised |
| --- | --- |
| Library, migrations, store and ingestion | Viewer, API, MCP, quote verification and empty-library integration tests |
| Quote matching and verification | Matcher/property tests, API/protocol tests, CLI and document audit |
| Document reader, policy and audit models | Full document engine, source resolver, CLI and HTML report tests |
| Reference resolution | Both document audit and legacy MCP audit, including newly uploaded sources |
| CLI and synthetic generator | Real subprocess checks for success, failure, invalid input and preservation |
| Static scripts | PDF highlight and literal clipboard tests |

Lint uses a fixed correctness/import/modernization rule set (`E4`, `E7`, `E9`, `F`, `I`, `UP`) so that new linter releases do not silently change the release policy. Additional style recommendations were reviewed separately; existing ValueError API contracts and bounded caches were preserved. Strict mypy checks the new CLI, library initialization and migration entrypoints. This is not a claim that the entire inherited viewer is strictly typed.

## Interpretation limits

A source-text match is not a scientific entailment verdict. Paragraph candidates are bounded BM25 retrieval followed by lexical comparison; the report records the budget. A printed locator is mechanically checked only when its explicit page mapping is supplied. Image contents are reported for visual review. Imported machine text retains that provenance. An audit can therefore complete with review findings even when there are no error-level discrepancies.
