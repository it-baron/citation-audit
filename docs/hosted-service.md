# Hosted Citation Audit

The hosted adapter is separate from the local CLI, viewer and stdio MCP. It never
reads a saved local connection or an existing research archive. Only synthetic
fixtures belong in this repository.

## API contract

Every protected request sends exactly one `X-Api-Key` or an
`Authorization: Bearer <token>` header. Duplicate or conflicting credentials
are rejected before any platform call; malformed Bearer headers never fall back
to API-key access. Opaque Bearer tokens are bounded to 2048 characters. The adapter
calls the configured platform entitlement endpoint for service `citation-audit`,
with only the selected credential header.
It requires an unlimited entitlement for that service and a nonblank opaque
account ID. Authenticated Free accounts can use every hosted function with the
explicit `grantType: "free"` variant. The shared gateway permits 10 requests per
second per IP for Free access; the USD 5/month paid plan raises this to 100 across
services, with the same functionality. Citation does not infer a rate tier.
Paid access retains `subscriptionStatus: "active"` and a future
timezone-qualified `validUntil`. Administrator access uses
`grantType: "administrator"`. Free and administrator grants contain neither
subscription field. Unknown or mixed grant variants are rejected; every library
and source file remains scoped to its platform account.
Missing/revoked credentials return 401; IP restrictions, insufficient OAuth
scope or an expired paid DTO return 403. An expired paid DTO is never converted
to Free locally: the platform must supply the current grant. Backend failure or invalid success
payload 503. Redirects are rejected, TLS verification is mandatory in production,
and the upstream timeout is five seconds. Credentials and entitlement responses are
neither persisted nor cached. A separate configured `PLATFORM_INTERNAL_TOKEN` is
sent as `X-Aileron-Service-Token` only to the exact central entitlement endpoint.
It bypasses the shared public request budget, never key or grant checks;
client-supplied service-token headers are ignored. Worker environments
do not inherit this secret. Responses use `Cache-Control: no-store`.

The platform validates opaque OAuth tokens with its authorization server on
every request, including active status, account identity, exact resource
`https://citation-audit.aileron-tech.com/mcp` and scope `citation-audit:mcp`.
The adapter has no direct Hydra connection and does not forward credentials to
library workers or downstream tools. Invalid/expired/revoked or wrong-audience
tokens return `401/invalid_token`; insufficient scope returns
`403/insufficient_scope`. Both responses carry the appropriate Bearer challenge.
All 401 responses advertise the public protected-resource metadata URL at
`https://citation-audit.aileron-tech.com/.well-known/oauth-protected-resource/mcp`.
The gateway owns that public path and its root alias, with authorization server
`https://platform.aileron-tech.com` and the same resource/scope. Authorization
server discovery and PKCE client registration belong to the platform.

The private adapter requires one `X-Aileron-Ingress` matching its configured
ingress secret and one literal IP in `X-Aileron-Client-IP`. The trusted gateway
overwrites both from its own connection context; public clients supply neither.
Missing or invalid ingress authentication returns 403; missing, multiple or
invalid addresses return 400 before the entitlement service is contacted.
IPv6 is canonicalized and IPv4-mapped IPv6 becomes IPv4; lists, ports and scoped
addresses are rejected. The adapter sends this validated IP as
`X-Aileron-Original-Client-IP` only in its authenticated platform callback.
The platform checks an API key's allowlist before granting any access variant.
OAuth remains subject to central account and token authorization; it does not
turn an API key into an unrestricted Bearer token.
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
- `POST /api/process`: one bounded upload and one research operation, with
  mandatory deletion before returning its complete JSON result (see below).
- `GET /files/{id}`: authenticated original bytes with range support. IDs are
  looked up only in the authenticated account's preexisting library. New atomic
  uploads are deleted, so their IDs always return 404 after processing.
  Unknown/foreign IDs return 404.
  A browser preview must fetch with a credential; there are no public signed URLs.
- `GET /openapi.json`: public schemas for the HTTP tool and source routes.
- `GET /health`: public process liveness, not merchant or entitlement readiness.
  An authorization outage leaves liveness healthy and protected requests closed.

Tools: `search_quotes`, `list_documents`, `get_document`, `get_quote`,
`get_quote_context`, `verify_quote`, `get_bibliography`, `upload_document`.
Upload accepts `filename`, `content_base64`, optional title/authors/year/doi,
and an optional `operation` object with the schema below.
Every hosted upload runs in a new temporary library and receives unpredictable
document and quotation IDs, including repeated identical bytes. It indexes
machine-extracted text, returns document contents, and deletes the source,
extraction artifacts, SQLite indexes and temporary files before responding.
It does not confer reviewed-transcription or scientific-support status. There is
no remote arbitrary-path import, local-library configuration or filesystem scan.
The local evidence-graph and DOCX-path audit tools are deliberately not exposed.

All metadata, quotations, source hashes and files are scoped to a SHA256 directory
of the platform account identity. Versioned database migrations and initialization
locks are reused. Tenant directory or registry symlinks are rejected. No client
can select another account by an argument or header.

## Processing one file

The authenticated internal adapter accepts:

```json
{
  "upload": {"filename": "example.pdf", "content_base64": "..."},
  "operation": {"name": "verify_quote", "arguments": {"text": "Literal text"}}
}
```

`operation` defaults to `get_document` with empty arguments. Its name must be
one of the seven existing research tools. Document/source arguments are derived
from this upload; arbitrary or previous IDs are rejected. `get_quote` and
`get_quote_context` instead require `quote_text`, optionally `pdf_page`, matching
exactly one indexed passage in the current document. Their original MCP schemas
are unchanged. Other arguments retain their existing tool validation.

The response is `{"processing_id":"<fresh UUID>","result":{...},
"retention":"deleted_after_result"}`. The result retains literal text,
bibliography, hashes and page locators, but contains no expired file links or
server paths. The caller must resend the file for another operation; the browser
can retain the selected File in memory. `upload_document` over MCP or
`/api/tools/upload_document` uses the same atomic path: place `operation` beside
`filename` and `content_base64` in the tool arguments. Omitting it uses the
default operation. MCP agents can therefore run all research operations with
the file attached each time, without requiring a separate REST client.
It no longer creates a durable library entry. Ordinary read tools can still read
preexisting hosted account libraries; this rollout does not delete those archives.
Local CLI/stdio libraries retain their existing append-only and SHA-deduplication
behavior. Current hosted processing has no paid-history exception.

Each job lives only beneath the service-owned `.citation-processing-v1`
namespace. A UUID directory, ownership marker and inherited OS lock distinguish
it from legacy account data. Child processes are stopped and reaped before
cleanup; a lock held by a surviving worker prevents deletion beneath it.
Failure and client cancellation also clean their workspaces. Startup, periodic
30-second scans and shutdown remove only marked, unlocked abandoned jobs, using
a bounded scan and refusing symlinks. No legacy library is adopted or swept.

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
and the shared per-IP request budget; forward the selected `X-Api-Key` or
`Authorization` header, `Accept`,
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

Rollout is additive: start the new isolated service, verify health and Free/paid/denied
requests, then route the domain. Rollback removes that route/container while
preserving the new service volume. Existing local libraries and registries are
never migrated by the hosted deployment.

## Verification

`uv run --python 3.12 --extra hosted python -m unittest tests.test_hosted_processing tests.test_hosted_server tests.test_hosted_oauth tests.test_hosted_library tests.test_hosted_limits`

Real loopback HTTP tests exercise platform authorization, initialize/list/tools,
text and PDF upload with fresh IDs, quote/context/hash/page/bbox retrieval within
each operation, deletion before response, post-result original/range denial,
two-account denial, revocation, expired paid DTOs,
malformed responses, unavailable authorization, Origin/header/schema and size
checks, separate Free/administrator grants, mixed-grant rejection, ingress spoofing,
canonical IP forwarding and central IP denial, partial-body admission,
OAuth credential exclusivity, scope/resource challenges, per-request revocation,
cross-credential account identity, redirect refusal and token confinement,
expansion metadata rejection, stdout/stderr
bounds, timeout/disconnect/crash cleanup, legacy-data preservation and Linux
memory-allocation denial. Earlier retained-upload receipts describe the previous
contract and remain historical evidence. Synthetic sources only; no live payment
is performed by these tests.

MCP review: distinct jobs 8/8; naming follows existing verb/object tools 8/8;
size 8 tools (within 3-15); lifecycle covers import, discovery, reading,
literal verification and source/context access. Semantic assessment remains an
agent/reviewer responsibility, never a tool-verdict claim.
