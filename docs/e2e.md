# Sequential Citation acceptance

REQ-012. Run this project only after the previous product's acceptance process
has finished and released its services. Each run requires a NEW output directory;
earlier evidence is preserved. These are explicit acceptance commands, separate
from the default unit-test discovery.

Install the project's normal Python dependencies and hosted extra. The offline
mode also requires Git, Git LFS, Poppler (`pdftotext`) and POSIX process groups.
Missing prerequisites and missing scenario coverage FAIL; they never become a
passing skipped test.

```sh
python -m tests.e2e --mode offline --output /tmp/citation-offline-run-1 \
  --plugin-zip /path/to/citation-audit-hosted-0.3.5.zip
```

The runner uses actual CLI processes, temporary Git/LFS repositories, the real
Citation HTTP adapter and extraction workers. Only the GitHub metadata and
central entitlement services are fixture boundaries. This does not claim that
GitHub, Paddle, Hydra or Ory ran. Nothing is committed or pushed; the default
personal library configuration is never used. Synthetic PDFs and properly
numbered DOCX references are generated in a temporary directory.

The CLI flow tests setup create/connect/status, import and duplicate reuse,
good/bad/unresolved-source audits, preserved existing reports, literal context,
graph validate/search, private GitHub preparation, public/missing-remote denial
and stalled GitHub response handling. A stalled provider must return the CLI's
own bounded failure; an outer harness timeout does not count as that success.

The HTTP flow dynamically compares `tools/list` with `tests/e2e/scenarios.json`
and executes EVERY declared tool. Adding a tool without a scenario fails.
It checks exact and altered quotation wording, physical page, bounding box,
source SHA256, original bytes and range reads, invalid authentication/input,
unknown IDs, forbidden server paths, two VALID accounts and foreign synthetic
source isolation. A final valid call proves recovery after rejected calls.
The offline body-admission case aborts a partial request and proves that a new
request can use the released slot. The hosted source currently supports
2025-11-25 and 2025-06-18. Modern 2026-07-28 is tested as an explicit unsupported
revision, followed by legacy fallback; no modern-support claim is made.

The five packaged skills are mapped to executable workflows in the manifest.
This verifies the commands and protocol operations that implement those skills.
It is NOT a model-behavior evaluation: choosing the proper skill, asking a user
for authorization and judging scientific support still need separate agent
evidence. Earlier configured-model acceptance reports must retain their own
model, transport and scenario limits. A literal match or valid hash never proves
scientific support.

## Explicit live OAuth acceptance

Use only a dedicated synthetic tenant and a separately authorized second account.
The test imports one synthetic PDF into the primary account and a unique small
synthetic text into the second account. There is no deletion tool, so these
synthetic records remain. Do not select real research libraries for this test.

Create a local mode0600 JSON file through the normal secure credential flow:

```json
{
  "primary": {"header": "Authorization", "value": "Bearer REPLACE_WITH_REAL_OAUTH_TOKEN"},
  "secondary": {"header": "X-Api-Key", "value": "REPLACE_WITH_OTHER_ACCOUNT_KEY"}
}
```

These are placeholders, not credentials. The primary MUST use OAuth. The second
credential must belong to a different account with working access; simply using
an invalid token does not demonstrate tenant isolation. Keep this file outside
Git. The runner does not print tokens, add them to command arguments, or write
them into receipts. Failed or expired credentials fail the live run rather than
substituting API-key access for OAuth evidence.

```sh
python -m tests.e2e --mode live --output /tmp/citation-live-run-1 \
  --credentials-file /secure/path/reviewer-accounts.json \
  --plugin-zip /path/to/citation-audit-hosted-0.3.5.zip
```

Requests are serialized without fixed pacing. A genuine429 with the known
admission error and a Retry-After of1 or2 seconds permits one bounded retry;
the receipt records such waits. Other failures are not retried. Individual HTTP
attempts have45-second total limits,30-second read
limits,1MiB request and4MiB response caps. SSE is parsed only within those bounds.
Each workflow has a480-second deadline. Subprocess stdout/stderr are bounded;
only owned POSIX groups receive TERM then KILL, with a bounded disappearance
check even after their leader exits. Real stubborn-descendant probes verify the
harness cleanup itself separately from product timeout checks. Source files and
temporary stores are cleaned up; report directories remain.

An offline PASS and a live PASS are different evidence. Record both. Neither
means an OpenAI/Claude automated scan passed or a marketplace reviewer approved
the plugin. Live mode covers hosted operations only; combine it with offline
mode for deterministic CLI and skill-workflow coverage.

## Retained baseline

The first saved offline run completed29 checks in76.991 seconds. The first live
run failed at upload_document after protocol/inventory passed; the MCP response
reported isError without a retained cause. A diagnostic run with error/fixture
retention completed16 checks in9.526 seconds. Its synthetic PDF has a fresh run
identifier, so it is not an exact-byte replay of the failed upload. No product
code or deployment changed between these two live runs; the first failure is
unresolved, not fixed by a passing rerun. See the original append-only receipts:

- [Offline](e2e-receipts/2026-12-03-v1/offline.json)
- [Initial live failure](e2e-receipts/2026-12-03-v1/live-initial-failure.json)
- [Diagnostic live run and tool metadata](e2e-receipts/2026-12-03-v1/live-diagnostic.json)

The metadata receipt observes that get_quote prefixes get_quote_context. It
does not assign a Glama score or rename the public tool contract. A separate
fixed heuristic/BM25 rubric and final model assessment are distinct work.
