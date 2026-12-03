# Requirements

- REQ-001: Portable local viewer, bibliography, BM25 search, source previews and append-only imports work with a newly initialized empty library.
- REQ-002: A declarative document audit checks quote wording, source identity, source bytes and page locators, reports unsupported checks honestly, and supplies useful exit codes.
- REQ-003: Distribute a standalone package without personal data, private provenance or repository history; preserve third-party licenses and verify the installed package.
- REQ-004: Retrieve a quotation's literal source context, adjacent indexed passages, bibliographic identity, page locators and current source-hash validation for an LLM to assess support; do not infer semantic support or combine ambiguous sources.
- REQ-005: Validate and search a declarative problem/context/claim/evidence graph using active literal source provenance; retain proposed/reviewed assessments explicitly, suggest cross-context analogies from declared metadata, and never turn lexical scores or validation into semantic approval.
- REQ-006: Explicit onboarding connects an existing library read-only or creates an empty one outside any Git requirement; validated local configuration persists atomically, ambiguity is actionable, and failed setup preserves the previous connection.
- REQ-007: One explicit command prepares the connected library for a verified private GitHub repository, portable registered-file snapshots, Git LFS and an immutable observe-mode Action; preserve external sources, existing conflicts and the Git index, then switch the active connection only after successful preparation.

- REQ-008: A separate CLI-only catalog plugin provides explicit local onboarding, document audit and source-context workflows without MCP configuration, preserving the full local MCP plugin.
- REQ-009: Hosted account libraries isolate uploaded documents and their source context by authenticated platform account, without using local personal connection settings. The hosted MCP and OpenAPI surface validates the shared platform entitlement on every request, imports bounded document bytes, and protects metadata, quote context and source-file access; local CLI and stdio behavior remain intact.
- REQ-010: Hosted access accepts a distinct platform administrator grant without inventing a paid subscription, preserves account isolation, and forwards a validated original client IP only from authenticated ingress for central per-key IP restrictions.
- REQ-011: Hosted OAuth Bearer access uses the same per-request central entitlement boundary and account isolation as API keys, rejects ambiguous credentials, confines tokens to the fixed platform callback, and supplies standard protected-resource and insufficient-scope challenges.
