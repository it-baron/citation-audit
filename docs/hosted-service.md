# Hosted Citation Audit

The hosted adapter is separate from the local CLI, viewer and stdio MCP. It never
reads a saved local connection or an existing research archive. Only synthetic
fixtures belong in this repository.

## API contract

Every protected request sends `X-Api-Key`. The adapter calls the configured
platform entitlement endpoint for service `citation-audit`, with the same header.
It accepts only an active unlimited entitlement for that service, a nonblank
opaque account ID, and a future timezone-qualified `validUntil`. Missing/revoked
keys return 401, unpaid/expired access 403, backend failure or invalid success
payload 503. Redirects are rejected, TLS verification is mandatory in production,
and the upstream timeout is five seconds. Keys and entitlement responses are
neither persisted nor cached. Responses use `Cache-Control: no-store`.

- `POST /mcp`: stateless Streamable HTTP, JSON responses; supply
  `Accept: application/json, text/event-stream`. Initialize using MCP 2025-11-25
  or 2025-06-18. No session identifiers are issued. Notifications return 202;
  GET/DELETE return 405 because there is no server-initiated stream/session.
- `POST /api/tools/{name}`: the same tool argument schemas as MCP.
- `GET /files/{id}`: authenticated original bytes with range support. IDs are
  looked up only in the authenticated account. Unknown/foreign IDs return 404.
  A browser preview must fetch with the key; there are no public signed URLs.
- `GET /openapi.json`: public schemas for the HTTP tool and source routes.
- `GET /health`: public process liveness, not merchant or entitlement readiness.
  An authorization outage leaves liveness healthy and protected requests closed.

Tools: `search_quotes`, `list_documents`, `get_document`, `get_quote`,
`get_quote_context`, `verify_quote`, `get_bibliography`, `upload_document`.
Upload accepts `filename`, `content_base64`, and optional title/authors/year/doi.
It preserves source bytes, deduplicates SHA256 and indexes machine-extracted text.
It does not confer reviewed-transcription or scientific-support status. There is
no remote arbitrary-path import, local-library configuration or filesystem scan.
The local evidence-graph and DOCX-path audit tools are deliberately not exposed.

All metadata, quotations, source hashes and files are scoped to a SHA256 directory
of the platform account identity. Versioned database migrations and initialization
locks are reused. Tenant directory or registry symlinks are rejected. No client
can select another account by an argument or header.

## Deployment

Build `Dockerfile.hosted` from a pinned repository commit. The image copies only
package source, license and packaging metadata; it never copies a host library.
It includes Poppler and PDFium for PDF extraction and runs as UID/GID 10001.
Mount a new writable service-only volume at `/data`, owned by that identity.
Do not mount the Docker socket, home directories, PhD repositories or host roots.

Environment:

| Name | Default |
| --- | --- |
| CITATION_HOST | 0.0.0.0 in the image; 127.0.0.1 in the CLI |
| CITATION_PORT | 49402 |
| CITATION_STORAGE | /data |
| PLATFORM_ENTITLEMENT_URL | https://platform.aileron-tech.com/api/entitlements/check |

Bind only `127.0.0.1:49402` on the host. The platform gateway owns public routing
and the shared per-IP request budget; forward `X-Api-Key`, `Accept`,
`MCP-Protocol-Version` and `Range`. Route source/API requests through the same
gateway budget. CORS is disabled; unsolicited browser Origins return 403.
The platform playground calls the service from its authenticated server boundary.

Recommended limits: 512 MiB memory, 0.75 CPU, 64 PIDs, read-only container root,
a bounded writable `/tmp` (128 MiB), and a persistent `/data`. There is one active
library operation per process; concurrent operations return 503/server_busy
instead of building an unbounded queue. Uploads are limited to 10 MiB (base64 JSON
is bounded separately), JSON body reads to 15 seconds, extraction subprocesses to
180 seconds. Use a proxy response timeout of at least 190 seconds. These are
operational request limits; the adapter does not meter subscription credits.
Run one instance for this storage volume. Monitor volume capacity independently.

Rollout is additive: start the new isolated service, verify health and paid/denied
requests, then route the domain. Rollback removes that route/container while
preserving the new service volume. Existing local libraries and registries are
never migrated by the hosted deployment.

## Verification

`uv run --python 3.12 --extra hosted python -m unittest tests.test_hosted_server tests.test_hosted_library`

Real loopback HTTP tests exercise platform authorization, initialize/list/tools,
text and PDF upload, duplicate handling, quote/context/hash/page/bbox retrieval,
original/range access, two-account denial, revocation, expired/unpaid access,
malformed responses, unavailable authorization, Origin/header/schema and size
checks. Synthetic sources only; no live payment is performed by these tests.

MCP review: distinct jobs 8/8; naming follows existing verb/object tools 8/8;
size 8 tools (within 3-15); lifecycle covers import, discovery, reading,
literal verification and source/context access. Semantic assessment remains an
agent/reviewer responsibility, never a tool-verdict claim.
