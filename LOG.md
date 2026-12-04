# Change log

## 0.1.0

Extracted a portable local quotation library, HTTP/OpenAPI viewer and MCP server with generic initialization and append-only source imports. Added a declarative whole-document audit CLI, per-paragraph source candidates, lexical scores, character differences, JSON/HTML reports and a reusable GitHub Action. Preserved literal quote verification separately from paraphrase review and source provenance.

Exported only authored code, synthetic tests/examples and licensed third-party static assets into a fresh repository. Removed private paths, research data, saved-proposal shortcuts and prior history. Release checks are documented in docs/verification.md.

Release candidate validation: 98 Python tests, 7 JavaScript tests, configured Ruff 0.17.6 and strict mypy on new CLI/library/migration entrypoints passed. Independent review verified the exact wheel, 234 packaged files, all integrity records and 14 license notices; no private data or identifiers were present. Synthetic negation/DOI/page/input regressions cover the defects found during review. Original third-party license whitespace is intentionally preserved. Candidate wheel SHA256: ceec614f8fafa41d46a5f4cd2443e03c623a99c79752827799282f143a201e5b.

Extended the release with source-context retrieval through CLI, HTTP and MCP, and a declarative problem/context/claim evidence graph. Graph validation checks literal evidence, source hashes and pages, while search returns scoped claims and proposed analogy candidates. The graph and LLM review procedure keep scientific assessment separate from lexical matching and structural validity. Context caches invalidate for SQLite WAL changes and still verify source bytes on every request.

Final context/graph candidate checks: 125 Python tests, 7 JavaScript tests, Ruff 0.17.6 and two strict mypy scopes (CLI/library/migrations and context models/schema/retrieval) passed. The second scope follows inherited imports silently; this is not whole-project strict typing. Independent wheel review verified 241 package files, 247 archive entries, every RECORD hash, 14 license notices and no private research content. Wheel SHA256: 9acc06a3eba46931664787c29d6b6f2ea4eb6433127e40b005ce0bce12e59ee1.

## Unreleased

### Changes

Added a GitHub-rendered README report example and the original JSON/HTML outputs from the released CLI's synthetic bad-document demo. The actual run reports 4 paragraphs, 1 quotation mismatch and exit code 1; its closest quote alternative scores 0.920528 despite an inserted negation. The excerpt distinguishes the quote score from the whole-paragraph score and preserves machine-extraction and semantic-review limits. Verified artifact bytes, displayed values, relative links and absence of private data. No runtime code, action metadata or release tag changed.

## 0.2.0

### Changes

Added explicit connect/create/status library setup shared by the CLI and configured MCP server. Existing libraries are validated without extraction or source changes. The MCP server starts without a library, exposes setup tools, and reads connection changes on the next request without restarting.

Added a common GitHub setup command for users and plugin agents. It checks a private GitHub destination, exports registered sources with consistent SQLite backups when necessary, prepares Git LFS and an observe-mode audit workflow, and returns exact Git commands without changing the index or pushing data. Successful external transfers switch the local connection to the repository copy. Generated manifest history records subsequent library additions; custom artifacts remain protected.

Added shared Claude Code and Codex plugin bundles with library setup, GitHub setup and source-grounded review skills. The bundled MCP configuration pins a public runtime commit. Installation contains no library data and does not upload documents. Git marketplace distribution and official directory review are separate publication states.

### Fixes

Preserved the established MCP tool-error response for empty quotation text while rejecting empty setup paths before filesystem access. The original quotation assertion was retained and a configured-mode regression was added after reproducing the failure.

### Verification

The first release-wide run executed 165 Python tests: 164 passed and the quotation error-contract regression failed. After the fix, all 32 affected quotation, context and MCP tests passed. The 15 GitHub setup integration tests exercise real Git/LFS and mock only GitHub service responses; five independently reproduced setup defects were fixed and rechecked. Seven JavaScript tests, configured Ruff and strict mypy scopes passed. Native Claude and Codex plugin discovery and schema validation passed; official directory submission remains a separate release step.

Final [public CI](https://github.com/it-baron/citation-audit/actions/runs/47146784372) passed all 166 Python tests, seven JavaScript tests, static checks and the valid/invalid synthetic composite-Action flows. Independent wheel review verified 255 RECORD entries, 249 source-equal package files and 14 licenses, with no private data. Wheel SHA256: a48916dd0345a3b01ff4e1707166720bb72925e533b6d9a62b18f06c8c545db9. The pinned plugin runtime was launched through uvx: version 0.2.0, twelve tools, explicit setup-required response and clean process exit; the user's default configuration remained unchanged.

## Plugin 0.2.1

### Fixes

Shortened the Codex directory description to "Verify quotes against sources" (29 characters) and advanced both plugin manifests to 0.2.1. The Python package and GitHub Action remain 0.2.0; the MCP runtime remains pinned to 1b2053211f1f94ffeb6713dcd1c11cae6f844026.

Verified the shared plugin and MCP schemas, strict native Claude validation with no warnings, and native Codex discovery of 0.2.1. This metadata correction does not establish approval or publication in either official directory.

## CLI plugin 0.1.0

### Changes

Added the separate `citation-audit-cli` catalog package (REQ-008), with explicit
CLI library setup, document/context review and private GitHub setup skills. Both
marketplace manifests retain the full MCP package and add the CLI alternative.
The new package contains no MCP declarations and pins the same public runtime
as the existing package. Core code and local MCP/onboarding remain unchanged.

### Verification

Native Claude plugin and marketplace validation, all three skill validators and
the published plugin JSON schema passed. The pinned uvx runtime completed an
isolated synthetic setup/create/status, PDF import, positive audit (exit 0),
negative audit (exit 1) and context flow with exact text and current source hash.
No personal configuration or research library was used. Seven affected CLI tests
passed with the declared dependencies under Python 3.12. The initial system
Python run had three failures because pypdfium2 was not installed; no assertion
or source change was made to hide that environment failure.

Wingbox queries: `quick research`, `quick mcp`, `quick cli`, `quick library`,
`analyze citation_audit/mcp_server`, `analyze citation_audit/app`,
`analyze citation_audit/ingestion`, `analyze citation_audit/store`,
`analyze citation_audit/graph_cli`, `analyze citation_audit/setup_cli`,
`analyze tests/test_cli`, `flow citation_audit/api upload`, and
`impact citation_audit/cli.py 2 --json`. The CLI has no graph-listed dependents;
its real subprocess tests cover the entrypoint. Pre-edit impact queries for
both marketplace manifests, REQUIREMENTS.md and LOG.md returned not-source;
their dependents are not represented in the graph, so direct JSON/document
inspection and native validators were used. New package files are metadata,
skills and existing public assets; no source functions or tests changed.

This verifies the package, not an official directory publication or a hosted
service. Hosted identity and upload contracts remain a separate coordinated
delivery.

## Hosted account libraries and HTTP MCP (REQ-009)

Added a separate hosted adapter with per-request shared-platform entitlement
checks, stateless HTTP MCP, shared-schema OpenAPI tool routes and authenticated
original-source ranges. Eight tools support bounded import, BM25 discovery,
quotation/context/provenance retrieval and literal verification. No remote
filesystem-path or personal local-connection operation is exposed. Account
identities map to isolated hash directories; initialization uses migrations and
locks, and tenant/registry symlinks are rejected. Local APIs and stdio behavior
are unchanged. Hosted dependencies are optional; CI installs that extra.

Verification: 29 affected HTTP/storage/local MCP/library tests passed under
Python 3.12; strict mypy passed all four hosted modules; Ruff and formatting
passed. The new HTTP tests initially failed because the new adapter did not yet
exist, then passed without relaxing assertions. A source-only linux/amd64 image
was built and run as UID10001 with a read-only root, 512MiB memory, 0.75CPU and
64-PID limit. Actual entrypoint health=200, anonymous MCP=401, Docker healthcheck
healthy; all nine new HTTP/storage tests also passed inside that image, including
real PDF extraction, physical page/bbox, source hash, byte ranges, two-account
isolation, revocation, expired/unpaid access and authorization network failure.
No live merchant payment, public deployment or private research data was used.

Wingbox: quick mcp/hosted_library/test_api; analyze mcp_server/api/store/app;
impact hosted_library.py and its tests before this integration's first edit;
impact queries for new auth/tools/server/tests before creation returned no-match.
The inherited storage slice had only post-creation impact in the prior session;
that timing miss is retained, not represented as a pre-creation check. Packaging,
workflow, requirements, log and Docker/docs are outside the source graph and were
inspected directly. After a single-thread refresh, impacts show hosted_auth ->
hosted_server/test_hosted_server; hosted_tools -> hosted_server -> HTTP tests;
hosted_library -> hosted_tools/test_hosted_library -> server. Those paths are
covered by the real HTTP and storage tests. create_app usages name the HTTP test.
Late typing-only refinements preserve these import edges; source was checked
because that graph snapshot predates those refinements. Runtime source is frozen
for independent review and coordinated platform deployment.

## Bound hosted extraction and admission before deployment (REQ-009)

Independent review found two release blockers in da0dbae: compressed DOCX bytes
were bounded but expansion/output were not, and a busy worker rejected requests
only after their complete bodies had been buffered. The original safe reproducer
and failing partial-body regression were retained; no OOM was triggered.

Request admission now precedes authorization and body reads. Concurrent protected
requests receive 503 and connection close; parser buffers/header sizes, keepalive,
production descriptor count and backlog are bounded. Every library operation uses
an isolated worker with Linux 128MiB address-space and 180-second CPU limits;
extraction inherits them and has a bounded 4MiB stdout/64KiB stderr stream. Worker
process groups are reaped on success, failure and timeout. DOCX entry count and
expanded sizes are checked before reading entries. Uploads require 1GiB disk
reserve plus 128MiB working headroom. Local ingestion retains its prior behavior
when its new optional limits parameter is absent.

The approved internal platform token is required at startup and sent only as
X-Aileron-Service-Token to the fixed entitlement endpoint. It never replaces the
user key or paid entitlement, is not forwarded from requests, and is omitted from
worker environments. Deployment documentation and CI type checks were updated.

Verification: 119 graph-affected tests passed locally, plus the later standalone
three-test resource suite; all 13 hosted/storage/resource tests passed in the
linux/amd64 image with 512MiB/no-swap, 0.75CPU and a read-only root. Linux memory
allocation above the worker cap raised MemoryError without an OOM; normal PDF
extraction/hash/page/bbox/ranges still passed. The reviewer's 566171-byte fixture
advertising 545259666 expanded bytes was rejected by metadata validation without
extraction. Actual entrypoint health=200, anonymous MCP=401, container healthy and
OOMKilled=false. Strict mypy passed five hosted modules; Ruff passed. The test
container used a larger virtual /tmp capacity solely so the synthetic libraries
could satisfy the production disk reserve; the memory cgroup remained 512MiB.

Pre-edit Wingbox impacts covered auth/server/tools/ingestion/tests and metadata;
new hosted_process/test_hosted_limits queries returned no-match before creation.
After the coordinated single-thread refresh, hosted_process names server/tools/
ingestion and direct resource tests; ingestion names API, CLI, store, context,
verification, reference audit and GitHub snapshot consumers. Their affected API,
CLI, MCP, library, context, verification, document-audit, graph and GitHub tests
were run (119 tests). run_bounded usages include the direct limit tests and the
extraction adapter; run_operation is exercised through real HTTP tests. The
third-party aiohttp parser source (outside this graph) was checked to confirm
that max_headers is enforced as a count. Production exposure remains held for
independent reassessment and the platform owner's coordinated rollout.

## Accept administrator grants and trusted client IPs (REQ-010)

Hosted authorization now accepts the separate platform administrator grant
without inventing a paid subscription or expiry. Paid responses retain their
existing contract; mixed and unknown grant variants fail closed. Both variants
remain tied to the returned account, with no cross-account library access.

Protected ingress requires the gateway secret and one canonical client IP.
Only that validated value is forwarded as the original client IP in the fixed,
service-authenticated entitlement callback. Public original-IP headers are
ignored. IP denials remain explicit, and the ingress secret never reaches the
platform or document workers. The deployment guide records the agreed headers
and required CITATION_INGRESS_SECRET setting. No 2FA enrollment is performed.

Verification: the administrator assertion first failed with
Denied(403, subscription_required). After implementation, ten local HTTP tests
passed; the final Linux image passed all 17 hosted HTTP, library and resource
tests under UID10001, read-only root, 512MiB/no-swap, 0.75CPU and 64 PIDs.
These include administrator isolation/revocation, mixed grants, forged/missing
ingress, duplicate/malformed IPs, IPv4-mapped normalization, central IP denial,
real PDF extraction and the previous pre-body/resource regressions. The test
container exited zero with OOMKilled=false. The actual entrypoint returned
health=200, untrusted ingress=403 and missing user key=401 behind trusted ingress.
Strict mypy 2.4.1 passed both changed source modules; Ruff 0.17.6 and diff checks
passed. Synthetic credentials and documents only; live deployment is coordinated
with the platform owner and is not implied by these local checks.

Wingbox impact preceded all edits: hosted_auth names hosted_server and its HTTP
tests; hosted_server names the same HTTP tests. The test file has no dependents.
Requirements, log and deployment documentation were reported as non-source.
A coordinated single-thread refresh and diff_functions identify parse_entitlement,
parse_client_ip, PlatformAuthorizer, create_app and main. Usages point to direct
parser tests and HTTP tests through create_app; main is exercised by the actual
container entrypoint. No unrelated source or research files were changed.

## Package the hosted MCP connection separately

Added plugins/citation-audit-hosted as Citation Audit 0.3.0, preserving the local
and CLI-only packages and their existing marketplace entries. The hosted bundle
declares the canonical remote endpoint, two source-grounded workflow skills,
original icons, MIT license and explicit hosted retention documentation.
Claude uses its required sensitive api_key user setting; the portable OpenAI
server declares API-key authentication with the X-Api-Key custom header and no
embedded headers or credentials. The package keeps the citation-audit identity
for the existing full OpenAI submission; it is not duplicated in the local catalog.

Verification: native Claude directory validation with --strict passed with zero
errors, warnings and directory findings; both skills passed skill-creator checks.
The portable plugin manifest passed the Agent Plugins 1.0.0 JSON schema. The MCP
transport uses streamable-http as documented by OpenAI. That generic MCP schema
currently forbids server extensions, while OpenAI's current packaging guide
requires extensions.com.openai.auth for authentication. The documented auth
declaration is retained; generic whole-MCP schema validation therefore remains
incompatible, and OpenAI portal validation is still required. Its public portal
also currently has no API-key connection flow. No unauthenticated workaround,
static key, publication claim or private document is included. This metadata-only
change did not rerun runtime tests; live rollout is owned by the platform task.

Wingbox queries for the new bundle paths returned no-match before creation;
manifests, documentation and skill instructions are non-code. The existing
validated CAD Claude userConfig contract and official OpenAI plugin/auth docs
were checked directly as cross-repository/public contracts. Existing catalog
entries and release tags are unchanged.

## Separate the Claude directory submission tree

The live Claude directory rejected the portable mcp.json in the combined 0.3.0
bundle because the Community organization cannot submit that additional file
with OpenAI extensions. Native strict directory validation had passed; it did
not cover this cloud policy. The directory's documented remedy is a dedicated
plugin subfolder, so plugins/citation-audit-claude-hosted now contains only the
Claude 0.3.1 manifest, its declared .mcp.json, skills and supporting public assets.
Required sensitive userConfig.api_key and authenticated remote HTTP are unchanged.
The portable OpenAI package, its existing ZIP and previous submissions remain
preserved. No file was disguised and authentication was not weakened.

Native Claude directory validation with --strict passed with zero directory
findings, and both skills passed validation. The ten-file tree passed privacy,
relative-link and required-sensitive-auth checks. The existing OpenAI ZIP hash
is unchanged. Live cloud validation of the new source folder remains the portal
owner's next check. Wingbox was queried before creating the non-code tree; no
runtime changes or repeat runtime tests were needed.

Separately, the live OpenAI portal rejected replacing the old full plugin's MCP
server with this hosted server: it requires a new plugin when servers change.
That was a server-identity restriction, not an observed API-key setup result.
The old draft is preserved and the portal owner is preparing a new submission.

## Give the hosted OpenAI package a separate identity

The OpenAI global upload flow also matched the original citation-audit package
name and rejected replacing its local MCP server. The portable hosted package
and its compatibility manifest now use citation-audit-hosted 0.3.1, with display
name Citation Audit. The MCP endpoint, server name and explicit API-key auth
declaration are unchanged. The Claude-only 0.3.1 source tree and previous ZIPs
remain byte-for-byte unchanged. No runtime source was changed.

The portable plugin manifest passed schema validation, and native strict Claude
validation of its compatibility manifest passed. Byte checks confirmed unchanged
MCP configuration, skills, Claude-only source and prior delivery archives. Wingbox
impact classified the four changed files as non-source before editing. The new
package identity still needs live OpenAI upload validation; no publication is
claimed by this packaging correction.

## Supply hosted listing terms metadata

The new hosted OpenAI entry accepted the separate package identity but reported
"Terms of service URL is required." Hosted package 0.3.2 now declares
extensions.com.openai.interface.termsOfServiceURL using the public platform terms
page, plus termsOfServiceUrl in its Claude compatibility manifest. The separate
Claude-only 0.3.1 submission tree remains unchanged.

The terms page returned HTTP 200; portable manifest schema and native strict
Claude directory validation passed with no errors, warnings or directory
findings. Byte checks confirmed unchanged MCP auth, the separate Claude-only
tree and all prior ZIPs. Wingbox impact classified the three changed files as
non-source before editing. No runtime source or skills changed.

The portal owner independently observed that OpenAI's API-key connection screen
fails with "Unsupported dashboard auth type: API_KEY". This metadata correction
does not resolve that portal limitation; the explicit API-key declaration is
preserved, and no public-directory publication is claimed.

## Accept account-scoped OAuth beside API keys

REQ-011 adds mutually exclusive API-key and Bearer credential variants to the
hosted boundary. Both use the fixed central entitlement callback on each
request, with the existing service token and authenticated original client IP.
OAuth tokens are bounded, never cached and never sent to library workers;
duplicate/conflicting credentials fail before the platform call. Existing paid
and administrator DTOs remain unchanged. The gateway owns public OAuth metadata;
the adapter emits resource/scope challenges and declares both HTTP auth options.

The first real Bearer upload test failed with 401 before implementation. Six new
loopback HTTP tests plus eleven existing hosted HTTP tests passed. Checks cover
chosen-header confinement, malformed/oversized/duplicate credentials, account
isolation across credential types, revocation, provider failure, mixed grants,
scope versus payment denials, trusted ingress, redirect refusal and 2048-byte
tokens. Final OAuth rerun also exercises source-file and MCP access. Ruff 0.17.6
and strict mypy 2.4.1 on the two changed source modules passed. Linux image and
live platform integration are separate delivery checks.

Wingbox impact preceded all edits: hosted_auth reaches hosted_server and
existing HTTP tests; hosted_server reaches those tests. The new OAuth test
imports the real PlatformAuthorizer/create_app and drives HTTP through both.
Diff-functions/usages show credential parsing and challenge generation wired
through the boundary; native HTTP tests reach the nested handler at runtime.
The requirement, service document and log are non-source graph exceptions.

## Prepare the hosted OAuth catalog connection

Portable hosted package 0.3.3 declares the dedicated public client
aileron-openai-citation-audit, platform authorization/token endpoints, exact
Citation MCP resource and citation-audit:mcp plus offline_access scopes. The
platform owner confirmed PKCE/public-none and rotating refresh support. Actual
portal callback registration and user sign-in remain deployment/portal checks;
package validation does not establish a connected or published catalog entry.
Onboarding and privacy text distinguish OAuth from the retained Claude API-key
compatibility connection. The separate Claude-only 0.3.1 tree is unchanged.

Portable manifest schema, native strict Claude compatibility and changed skill
validation passed. The published generic MCP schema does not model OpenAI's
auth extension; the package follows the current official OpenAI OAuth fields.
No credentials are bundled. Wingbox impact preceded all non-source edits.

The runtime image built from 1ad5228 passed 23 Linux HTTP/library/resource tests
in 20.289 seconds under UID 10001, read-only root, 512 MiB/no swap, 0.75 CPU and
64 PIDs; OOMKilled was false. Extra assertions confirm caller accountId input is
rejected and account-selection headers are not forwarded. The first entrypoint
probe ran before the listener was ready and got connection refused; logs then
confirmed readiness, and health 200, untrusted ingress 403 and missing credential
401 with resource challenge passed. Test containers and volumes were removed.

## Combine CLI workflows and hosted MCP for catalog review

Hosted package 0.3.4 includes local setup, document audit/context and private
GitHub preparation skills alongside the existing hosted OAuth MCP. The package
name, server URL, OAuth client, resource, scopes and both transport files remain
unchanged. Local commands use immutable runtime 7234835; their library selection
and storage are explicitly separate from the hosted account. The separate local,
CLI-only and Claude-only packages are unchanged.

Portable review metadata contains exactly five positive and three negative MCP
cases, a public synthetic PDF with its source hash and seeded quote identifiers,
release notes and the confirmed walkthrough URL. No reviewer credentials are
included. The walkthrough is described as the actual API-key browser playground,
not an assistant session or OAuth recording; reviewer OAuth protocol checks were
performed separately. Negative hosted cases do not silently fall back to local
filesystem execution.

Verification: seven existing CLI tests passed; all five skill validations and
the native strict Claude compatibility validator passed. Portable schema, review
case shape, relative links, privacy scan, unchanged MCP bytes, preserved other
packages and ZIP integrity passed. The pinned uvx runtime completed nine help
commands, isolated setup/create/connect/status, synthetic PDF import, an exact
DOCX audit (exit 0), an altered quotation/wrong-page audit (exit 1), and source
context retrieval (ready). The first smoke harness compared an uncanonicalized
temporary path; its assertion was corrected to compare the resolved path, and
the original failed harness was retained. No default user connection changed.
Wingbox source queries checked the real CLI/setup/GitHub command contracts;
pre-edit impact identified these package/document paths as non-source or new.
Catalog validation, approval and publication remain portal-owned checks.

## Correct directory starter prompts and capabilities

The OpenAI portal rejected package 0.3.4 because it contained four starter
prompts. Package 0.3.5 retains three prompts covering local CLI audits and hosted
source review, each within the official 128-character limit. It declares five
actual capability labels in extensions.com.openai.interface.capabilities, using
the documented array-of-strings format. OAuth transports, plugin identity, all
eight review cases and the walkthrough are unchanged.

Wingbox impact preceded these non-source manifest/log edits. Portable schema,
explicit prompt/capability bounds and unchanged review/auth assertions passed;
native strict Claude compatibility passed. The pinned CLI source is unchanged
from the previously exercised runtime, so the existing seven-test and real CLI
flow evidence remains applicable. The portal must rescan the corrected ZIP.

## Persist sequential Citation acceptance workflows

REQ-012 adds an explicit tests/e2e runner and scenario manifest for all eight
declared hosted tools and five packaged skill workflows. Real CLI, PDF/DOCX,
Git/LFS, HTTP/worker, two-account isolation, source hash/page/range and abort
recovery checks use synthetic material. Offline entitlement/GitHub responses
are provider fixtures; live mode requires actual OAuth and another valid
account. Skill command coverage is not an agent behavior or scientific-support
verdict. There is no fixed one-request-per-second pacing. A known admission429
may be retried once only with a bounded Retry-After; waits are recorded.

The harness owns process groups, caps stdout/stderr and HTTP bodies, and drains
full pipes after termination. Real10MB stdout/stderr and stubborn-descendant
probes pass, including a group whose leader already exited. The stalled GitHub
fixture returns the CLI's own60-second bounded failure, not an outer test kill.
Personal configuration, existing libraries and Git index are preserved. No
research files or credentials enter this commit.

Verification: offline29 checks PASS in76.991s. Initial live run failed after
protocol/inventory at upload_document with generic isError; retained unchanged.
The diagnostic run added safe error/fixture retention and passed16 checks in
9.526s, using a fresh synthetic PDF run identifier. No runtime/deployment change
occurred; this is not a claim that the initial failure was fixed. The runtime
currently erases processing exception details and logs rejection at INFO, so
the first cause remains unknown. Versioned JSON receipts are under
docs/e2e-receipts/2026-12-03-v1. Strict mypy initially found nine test typing
errors; all were corrected. Final scoped strict mypy and Ruff pass.

Wingbox quick/analyze/impact preceded source inspection and edits; new paths
were initially absent, then the graph exposed harness dependents cli_flows,
hosted_flows, local_hosted, process_checks and __main__. The offline runner
reaches all of them. Hosted flow is reached by both local and live runners.
Usages verifies these executable references; assertions were read separately.
Product runtime and plugin0.3.5 bytes are unchanged. Metadata naming observations
are observe-only; no fresh Glama score or marketplace approval is claimed.

## Bound worker cleanup and preserve safe failure diagnostics

REQ-009/REQ-012: A real 10 MB stdout/stderr regression reproduced a worker
cleanup hang before the fix: both cases reached the independent five-second
outer deadline. Cancelling bounded readers left a paused pipe while cleanup
awaited process exit without a deadline. Cleanup now discards remaining output
while terminating only the owned child/group, uses bounded TERM/KILL/reap waits,
and preserves the original output-limit, timeout or cancellation result.

Worker failures now retain an allowlisted exception-class and phase in the
internal envelope. The parent emits a WARNING containing those fixed values
only, including failures before or after a valid envelope. Arbitrary envelope
text, exception messages, document content, paths, account IDs and credentials
are excluded. The public generic processing-error contract is unchanged.
This improves future diagnosis; the first live upload failure recorded above
is still unexplained and is not claimed to be fixed.

Verification: RED was retained with three missing-diagnostic assertions and
two full-pipe subtest timeouts. Final 106 affected tests PASS in 42.758 seconds;
Ruff and scoped strict mypy PASS. New regressions use real workers for known
errors, parent process/response failures, both output channels in owned-group
and inherited-group modes, cancellation and subsequent-call recovery. Only
the malformed-envelope boundary is mocked for log-injection assertions.

Wingbox impact preceded edits/tests; diff_functions HEAD identified the six
changed functions and usages confirmed run_bounded/run_operation test callers.
Direct hosted_server/hosted_tools dependents are covered by hosted limits,
server, OAuth and observability tests. The ingestion path and its indirect
api/store/quote_context/quote_verification/reference_audit consumers are covered
by library, quotation, document audit, evidence graph and real CLI tests;
github_setup_snapshot is covered by real Git/LFS setup tests. Existing app and
example wrappers were not separately exercised in this focused runtime change.
Linux deployment verification remains a separate delivery step.

## Avoid draining an empty worker input

Linux CI run 47219105413 retained a failure after the cleanup fix: a child
that exited immediately could close stdin before an unnecessary drain of
zero input bytes, producing ConnectionResetError. The writer now skips
write/drain only when there are no bytes and still closes stdin for EOF.
Errors while writing nonempty input are not suppressed. The original
parent-envelope assertion remains intact and passed locally with all five
observability tests in the 63-test combined affected run. Linux verification
will use the combined runtime and metadata delivery image.

## Clarify tool selection and parameter metadata

REQ-013 adds readable titles and completes parameter descriptions for all eight
hosted tools. Descriptions distinguish topic discovery, one stored record,
neighboring source context, literal comparison and bibliography retrieval;
pagination is explicitly separate from physical PDF pages. Existing tool names,
arguments, defaults, bounds, annotations and operation behavior are unchanged.
Shared read-tool descriptions also improve the local stdio interface.

The frozen local deterministic BM25/heuristic assessment improved from 8.7078
to 9.6875 overall. Every tool now scores at least 8.75; all five packaged skill
descriptions score 10. Policy, query, rubric and plugin hashes are unchanged.
The get_quote/get_quote_context prefix warning is retained; no API rename was
needed. These are local rubric scores, not Glama scores, model judgments or
scientific-support proof. Baseline, final assessment and full tools/list metadata
are preserved in docs/mcp-assessment/2026-12-03-v1.

Verification: 63 affected tests PASS in 23.029 seconds, Ruff PASS, scoped strict
mypy PASS for hosted_process, hosted_tools and the new metadata tests. Tests
compare metadata-neutral schemas to the retained live contract (including the
actual title parameter), require readable descriptions and reject handoffs to
tools unavailable on the same transport. Wingbox impact preceded all edits:
mcp_server direct dependents are covered by MCP/setup and hosted HTTP tests;
hosted_tools/hosted_process/ingestion paths by limits, observability and hosted
library tests; quote/context protocol tests exercise the shared descriptions
and real stdio/HTTP flows. Local E2E and deployed OAuth acceptance remain
separate evidence; this entry does not claim a new deployment.

## Verify and deploy the combined Citation runtime

Source 7fb5e76328a17db6e3e5065a0e67ef0ea3b88d05 passed GitHub CI run
47221199369, including the unchanged Linux assertion that failed in run
47219105413. A clean git archive produced the Linux amd64 delivery image;
its compressed archive SHA256 is
b791d56b2423f26e53e1deb92dc91ca86a3f5beb409254c4bd0304800b7414da.

The nonroot, read-only, network-disabled 512 MiB/0.75 CPU probe passed all
11 worker-limit, diagnostic and metadata tests in 2.453 seconds, including
128 MiB worker allocation denial. The extra PDF probe initially used the
128 MiB /tmp filesystem and correctly hit the 1152 MiB upload disk reserve.
That failure is preserved. Changing only the probe storage to an explicit
/data mount passed PDF import, passage retrieval, original-source SHA256 and
exact assessed-metadata checks. Both probes reported OOMKilled=false; owned
containers and the first probe's linked anonymous volume were removed.

After the platform owner deployed that archive, actual reviewer OAuth
acceptance passed all 16 checks in 9.914 seconds: all eight declared tools,
literal/altered quotation handling, source hash/page/range, invalid credentials
and inputs, valid foreign-account isolation and subsequent-request recovery.
The deployed tools/list equals the frozen assessed metadata exactly. This is
protocol/entrypoint evidence, not an assistant behavior or scientific judgment.
The initial unexplained upload failure remains recorded as unresolved cause.
Sanitized Linux and final live receipts are appended under
docs/e2e-receipts/2026-12-03-runtime-v2; earlier receipts remain unchanged.

## Accept explicit authenticated Free grants

REQ-014 extends the central entitlement grant allowlist to `free` alongside
`administrator`. The paid DTO is unchanged. Account identity, service,
unlimited entitlement, mixed subscription-field rejection, credential/IP
checks and tenant isolation remain enforced. The adapter does not invent a
payment state or turn an expired paid response into Free access. Shared gateway
policy owns the Free 10/Paid 100 requests-per-second distinction; all hosted
functions share the same authorization gate.

Two new tests first reproduced the parser and HTTP 503 rejection. After the
one-line allowlist change, 19 affected OAuth/server tests passed in 10.841 seconds;
Ruff and strict auth-module mypy passed. The new real HTTP scenario uses a
central-provider boundary fixture and checks API-key/OAuth access, upload/read,
MCP inventory, original bytes, trusted IP forwarding, foreign-account denial
and revocation. Malformed identities, wrong services, unknown grant types,
missing fields and mixed subscription fields remain denied. Paid and admin
variants remain covered. This local proof is not a claim of production Free
access until the coordinated platform deployment is verified.

Wingbox quick/impact/usages preceded source and test edits. Impact names
hosted_server plus hosted OAuth/server tests; those real HTTP suites exercise
PlatformAuthorizer -> parse_entitlement -> the shared library/file boundary.
The unchanged E2E wrapper is not rerun here. A bounded non-symbol search found
obsolete unpaid-access wording in docs/hosted-service.md and corrected it;
historical receipts and published plugin versions remain unchanged.

## Erase each new hosted source after its result

REQ-015 follows the explicit per-result deletion policy, replacing the earlier
retained-upload contract. A new authenticated `/api/process` request accepts one
file and one existing research operation. MCP/HTTP `upload_document` uses the
same atomic path with `get_document` as its default. Every invocation creates
unpredictable processing/document/quotation IDs; repeated bytes are processed
in a fresh library. Literal quote selectors resolve only one passage from the
current source. Results retain scientific text, locators and hashes while
removing expired file links and server paths. Local imports keep their original
append-only, SHA-deduplicated behavior. Legacy hosted libraries are not swept.

Each atomic workspace has an exact ownership marker and an inherited OS lease.
Workers are stopped and reaped before originals, extraction files, databases
and temporary files are removed. Cleanup completes before a success response;
client disconnection and failures take the same path. Startup, periodic and
shutdown recovery examine only bounded, marked, unlocked processing directories,
rejecting symlinks. A reproduced race where the janitor wins after lease release
now treats an already-removed workspace as successful cleanup.

Verification used Python 3.12 and real loopback HTTP/subprocesses. The new
initial erasure test failed on the old persistent response (missing retention).
Eight atomic operation tests passed in 50.504 seconds; five focused crash,
client-abort and timeout checks passed in 10.708 seconds. The janitor race first
failed with FileNotFoundError, then all four workspace tests passed. A separate
inherited-child lease test verifies that recovery waits until the owned worker
is killed and reaped. The updated local hosted E2E passed 17 checks: all seven
research operations use the atomic HTTP adapter, while upload is exercised via
MCP. It does not claim that seven separate MCP ID lookups survive deletion.

The first existing hosted/OAuth/library/limits/diagnostic run passed 24 of 30
checks. Five failures and one error exposed old retention assertions plus an
unwanted empty directory from startup cleanup. Startup now leaves absent storage
unchanged; the old own-ID/range/duplicate expectations were explicitly replaced
with fresh-ID, literal content, stable SHA and deletion assertions. All six
failed cases then passed in 59.404 seconds. Historical retained-upload receipts
remain unchanged. Another 36 local-library, context, literal-verification and
metadata tests passed in 5.834 seconds. Ruff, Black and strict hosted mypy pass.
No live deployment or payment was exercised by these checks.

Wingbox impact preceded all edited Python files and tests. Ingestion reaches
API/context/verification and their suites; the 36 compatibility checks cover
those unchanged local defaults. Hosted tools/process reach server, limits and
metadata tests; the existing affected suites plus atomic HTTP tests cover them.
Lifecycle reaches server and its new tests; hosted_flows reaches local_hosted
and the E2E entrypoint, exercised through the real local driver. New atomic
execution is reached through the actual worker process and HTTP routes.
`wingbox analyze`, `impact` and `usages` were used; final queries retained the
reported stale-graph exception because the host's single build slot was occupied.
Reachability is not a claim that lexical verification proves scientific support.

## Keep atomic research available through MCP

A real MCP regression exposed the discoverability gap in the first atomic
adapter: clients could upload a file but needed a separate REST call to select
a research operation. The hosted upload_document schema now accepts the same
optional operation object; its seven supported names and literal quote selectors
are described in tools/list. Existing tool names, local MCP schemas and all prior
fields remain unchanged. The metadata test permits exactly this additive optional
field and still compares the remaining contract to the historical receipt.

The new MCP workflow first failed with -32602. All seven nested research
operations, malformed-operation checks and three metadata checks then passed
(5 tests, 19.643 seconds). The updated real local MCP E2E passed 17 checks and
records its dispatch method accurately: each operation resends the file through
upload_document.operation. The earlier atomic REST E2E remains valid evidence.
The gateway cross-review also found that its UUID validator requires canonical
hyphenated processing IDs. A real HTTP regression reproduced the mismatch;
responses now format their UUID canonically while internal directory names remain
strict hexadecimal. No persistent IDs or archive contents are restored.
Canonical UUID/default MCP upload plus all atomic REST research operations pass
(2 tests, 25.555 seconds). Final strict hosted mypy and Ruff pass; no package
version or dependency changes are required for the pinned deployment wheel.

## Keep threaded document parsing within hosted memory limits

A real Linux DOCX upload failed although the same synthetic source parsed on
macOS. The bounded worker's 128 MiB address-space limit was exhausted by glibc's
per-thread allocation arenas: synchronous parsing succeeded, threaded parsing
failed inside lxml, and a single arena allowed both under the same limit. The
worker now sets MALLOC_ARENA_MAX=1 before starting Python. CPU, memory, output,
cleanup and authentication limits are unchanged.

The new real threaded-DOCX regression failed on the deployed image before the
change. Six Linux checks then passed in a network-disabled, read-only 512 MiB
container, including the unchanged address-space denial, real HTTP/MCP DOCX,
PDF quote/context page 1 and page 2 rejection, and temporary-directory erasure.
The affected HTTP/MCP, limits, observability and OAuth suite passed 44 tests in
38.859 seconds; Ruff, Black and the existing strict hosted mypy invocation passed.
The original production PDF selector failure remains separate evidence until a
live retest; the same selector succeeded in the isolated old Linux image.

Wingbox analyze/impact ran before edits for hosted_process.py and both test
files. Its dependents include ingestion, hosted_lifecycle, hosted_tools and
hosted_server; the transport/processing/limits/observability/OAuth tests exercise
these paths. A single-thread graph refresh followed the change; diff_functions
identified run_bounded and the two test classes, and usages links run_bounded to
limits, observability and processing tests. No local-library contract changed.
