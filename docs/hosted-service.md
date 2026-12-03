# Hosted Citation Audit

The hosted adapter is separate from the local CLI, viewer and stdio MCP. It never
reads a saved local connection or an existing research archive. Only synthetic
fixtures belong in this repository.

## API contract

Every protected request sends `X-Api-Key`. The adapter calls the configured
platform entitlement endpoint for service `citation-audit`, with the same header.
It requires an unlimited entitlement for that service and a nonblank opaque
account ID. Paid access retains `subscriptionStatus: "active"` and a future
timezone-qualified `validUntil`. Administrator access instead requires
`grantType: "administrator"`, with neither subscription field present. Unknown
or mixed grant variants are rejected. An administrator grant bypasses billing
only; libraries and source files remain scoped to its platform account.
Missing/revoked keys return 401, unpaid/expired or IP-restricted access 403,
backend failure or invalid success
payload 503. Redirects are rejected, TLS verification is mandatory in production,
and the upstream timeout is five seconds. Keys and entitlement responses are
neither persisted nor cached. A separate configured `PLATFORM_INTERNAL_TOKEN` is
sent as `X-Aileron-Service-Token` only to the exact central entitlement endpoint.
It bypasses the shared public request budget, never key or grant checks;
client-supplied service-token headers are ignored. Worker environments
do not inherit this secret. Responses use `Cache-Control: no-store`.

The private adapter requires one `X-Aileron-Ingress` matching its configured
ingress secret and one literal IP in `X-Aileron-Client-IP`. The trusted gateway
overwrites both from its own connection context; public clients supply neither.
Missing or invalid ingress authentication returns 403; missing, multiple or
invalid addresses return 400 before the entitlement service is contacted.
IPv6 is canonicalized and IPv4-mapped IPv6 becomes IPv4; lists, ports and scoped
addresses are rejected. The adapter sends this validated IP as
`X-Aileron-Original-Client-IP` only in its authenticated platform callback.
The platform checks the key's allowlist before granting either access variant.
Its explicit `ip_not_allowed` denial remains 403. No client-supplied original-IP
header is forwarded. Browser playground requests must retain the browser's
trusted original address through the gateway, rather than substituting the
platform server address. The platform honors this callback header only on the
exact entitlement route under a valid internal token for `citation-audit`.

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
| PLATFORM_ENTITLEMENT_URL | https://platform.aileron-tech.com/api/entitlements/check (fixed production allowlist) |
| PLATFORM_INTERNAL_TOKEN | Required, supplied through the deployment secret file |
| CITATION_INGRESS_SECRET | Required, same secret as the platform gateway's MCP_INGRESS_SECRET |

Bind only `127.0.0.1:49402` on the host. The platform gateway owns public routing
and the shared per-IP request budget; forward `X-Api-Key`, `Accept`,
`MCP-Protocol-Version` and `Range`. Route source/API requests through the same
gateway budget. CORS is disabled; unsolicited browser Origins return 403.
The platform playground calls the service from its authenticated server boundary.
Keep the backend private: the gateway must overwrite `X-Aileron-Client-IP` and
`X-Aileron-Ingress`, and strip public `X-Aileron-Original-Client-IP`. Do not pass
an arbitrary browser `X-Forwarded-For` value as the trusted address. The ingress
secret is server configuration and must never be embedded in client settings.

Recommended limits: 512 MiB memory with no swap, 0.75 CPU, 64 PIDs, read-only
container root, bounded writable `/tmp` (128 MiB), and persistent `/data`.
The production entrypoint limits open descriptors to 128 and listen backlog to
32. Request admission precedes authorization and body reads: one protected
request runs at a time; a second returns 503/server_busy with connection close.
HTTP parsing uses an 8 KiB read buffer, 64 headers, 4096-byte line/field limits,
no transparent decompression and five-second keepalive. JSON body reads have a
15-second deadline and an explicit base64-aware size cap.

Every library operation runs in an isolated worker with Linux address space
limited to 128 MiB and CPU time to 180 seconds. Extraction descendants inherit
those limits. Worker and extraction output are capped at 4 MiB stdout/64 KiB
stderr; the outer worker process group is killed and reaped on success, failure,
timeout or cancellation. The total worker deadline is 185 seconds; extraction
has 180 seconds. Use a proxy response timeout of at least 190 seconds. Linux is
the production target; macOS development does not enforce the address-space cap.

Uploads are at most 10 MiB. DOCX central-directory metadata is inspected before
opening any entry: at most 4096 entries, 32 MiB per expanded entry and 64 MiB total;
encrypted archives are rejected. An upload also requires 1 GiB free disk plus
128 MiB working headroom. These are operational limits, not subscription credit
metering. A complex document may exhaust worker limits below the byte ceiling.
Run one instance for this storage volume and monitor capacity independently.

Rollout is additive: start the new isolated service, verify health and paid/denied
requests, then route the domain. Rollback removes that route/container while
preserving the new service volume. Existing local libraries and registries are
never migrated by the hosted deployment.

## Verification

`uv run --python 3.12 --extra hosted python -m unittest tests.test_hosted_server tests.test_hosted_library tests.test_hosted_limits`

Real loopback HTTP tests exercise platform authorization, initialize/list/tools,
text and PDF upload, duplicate handling, quote/context/hash/page/bbox retrieval,
original/range access, two-account denial, revocation, expired/unpaid access,
malformed responses, unavailable authorization, Origin/header/schema and size
checks, separate administrator grants, mixed-grant rejection, ingress spoofing,
canonical IP forwarding and central IP denial, partial-body admission,
expansion metadata rejection, stdout/stderr
bounds, timeout cleanup and Linux memory-allocation denial. Synthetic sources only; no live payment is performed by these tests.

MCP review: distinct jobs 8/8; naming follows existing verb/object tools 8/8;
size 8 tools (within 3-15); lifecycle covers import, discovery, reading,
literal verification and source/context access. Semantic assessment remains an
agent/reviewer responsibility, never a tool-verdict claim.
