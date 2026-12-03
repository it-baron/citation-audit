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

## Context and graph extension

Wingbox `impact` was run for context models/schema/retrieval, API, HTTP routing, MCP, CLI, legacy reference audit and graph modules before their edits. Its import dependents were covered by context, graph, quote verification, document audit and protocol tests. New graph files initially had no graph entry; a refreshed graph and CLI subprocess tests confirmed the new boundaries. Non-source Markdown, YAML and JSON files are outside the code graph and were inspected directly.

| Change boundary | Tests and real flow |
| --- | --- |
| Context models, schema and retrieval | `test_quote_context`: complete literal context, source ambiguity, changed/missing bytes, boundaries, cross-Store cache and SQLite WAL invalidation |
| API, HTTP and MCP adapters | `test_context_protocol`, `test_graph_protocol`, `test_mcp`: real transports, input bounds, source selection, schema and private path boundaries |
| Graph parsing, validation and search | `test_evidence_graph`: reference integrity, literal evidence, pages, hashes, review status, filtering and analogy candidates |
| CLI | `test_cli` and synthetic graph generator: installed entrypoints, exclusive reports, operational failures and source-context outputs |
| Legacy reference audit | Existing audit and context protocol tests, including non-default registry selection |

The MCP surface has ten distinct jobs. Review scores (0-2 each): distinct jobs 2, consistent verb/object snake_case naming 2, tool count within 3-15 range 2, domain lifecycle coverage 2. Search/discovery, document/context retrieval, import and validation are covered. Tool descriptions distinguish retrieval and provenance from semantic support; parameters carry required fields and bounds; read-only/open-world/idempotency hints reflect local behavior. `get_quote` retrieves a single record; `get_quote_context` adds validated source identity and adjacent passages.

The graph's structural status never changes a declared relationship from proposed to reviewed. A reviewed note records a contextual assessment and is not certified by the validator. External model inference is deliberately outside this deterministic package; the documented LLM procedure consumes the retrieved evidence.

## Library and GitHub setup extension

Wingbox `quick`, `analyze`, `impact` and `usages` scoped the connection, CLI, MCP and GitHub setup changes. Impact queries preceded existing source edits. Markdown, JSON and YAML returned `not-source` and were inspected directly. Two new plugin documentation files initially received their impact queries after creation, a recorded process miss. The import graph does not capture every subprocess protocol test; real CLI and stdio tests supplement its reachability evidence.

| Change boundary | Dependents and exercised tests |
| --- | --- |
| Connection models and adapter | `test_connection`, `test_setup_cli`, `test_mcp_setup`, `test_github_setup`: create/connect, schema validation, explicit paths, ambiguity, failed-save preservation and original-byte checks |
| CLI setup entrypoints | `test_setup_cli` and `test_github_setup`: real commands, JSON status, invalid input and exit codes |
| MCP connection lifecycle | `test_mcp_setup`, `test_mcp` and protocol suites: unconfigured tools, explicit-root compatibility, external CLI switch without restart, invalid saved configuration and quote/context/graph transports |
| GitHub preparation and source snapshot | `test_github_setup`: real Git/LFS, private-target validation, source hashes and path containment, live WAL and upload index backups, hooks, attributes, multiple manuscripts, preserved index and versioned manifests |
| GitHub workflow rendering | GitHub setup tests inspect relative inputs, immutable Action SHA, observe mode and LFS checkout; these tests do not represent a remote execution of the generated workflow |

Independent review reproduced and then verified fixes for omitted manuscript staging, post-import manifest refresh, nested LFS attribute conflicts, nonportable symlink paths and ignored Git inputs. A separate real Git test converted a pretracked SQLite blob to an LFS pointer while preserving its working bytes and an unrelated staged entry. Final connection-save failures may leave prepared files, which are returned in `created_paths`; this is not a transactional rollback guarantee.

Configured MCP exposes twelve tools, adding connection inspection and configuration to the ten explicit-root tools. On the four 0-2 measures, distinct jobs, consistent verb/object names, count within 3-15 and domain lifecycle coverage each score 2. Setup tool schemas distinguish connect/create and optional policy selection; their hints separate read-only inspection from local configuration writes. GitHub repository preparation remains a CLI operation used by the plugin skill.

The first release-wide run executed 165 Python tests and exposed one existing quotation-protocol error contract regression. The original assertion was retained. The strict CLI type-check scope also needed to include the new CLI adapters explicitly because that scope skips imported modules; no type assertion was suppressed.

The compatibility fix restores application-level handling of empty quote text while separately rejecting empty setup paths before filesystem access. A configured-mode regression failed before that fix and passed afterward. All 32 affected quotation, context and MCP tests then passed, alongside the 15 GitHub setup tests, seven JavaScript tests, Ruff and the expanded strict mypy scopes. The package does not claim exhaustive corner-case or whole-project coverage from these results.

The final [Linux CI run](https://github.com/it-baron/citation-audit/actions/runs/47146784372) passed all 166 Python tests, seven JavaScript tests and both synthetic composite-Action outcomes. The wheel's 255 RECORD entries, 249 package files and 14 license notices passed independent integrity and privacy checks. The exact plugin Git pin launched successfully through uvx and returned version 0.2.0, twelve MCP tools and `setup_required` with an isolated nonexistent config; it did not alter the user's default connection. Both client manifests passed native discovery/validation. These checks are distinct from official directory approval.
