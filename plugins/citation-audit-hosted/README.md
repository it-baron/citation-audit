# Citation Audit hosted plugin

Search an account-scoped source library, check literal quotations and page
locators, and retrieve surrounding evidence for scientific claim review.
The remote MCP endpoint is https://citation-audit.aileron-tech.com/mcp.
No local server, shell hook, personal library or credential is bundled.

## Connection

Get an API key from https://platform.aileron-tech.com and enter it in your
client's secure plugin connection settings. The platform checks the key, its
IP allowlist and current access grant on every request. Administrator grants
do not confer access to other accounts' documents.

Claude's manifest declares a required sensitive `api_key` and maps it to
`X-Api-Key` in `mcp.claude.json`. The portable OpenAI configuration in `mcp.json`
declares API-key authentication with the custom header `X-Api-Key`; it contains
no token or static credential headers. The OpenAI public submission portal
currently lacks the API-key connection flow, so a valid package alone does not
complete MCP setup; publisher assistance from OpenAI is required. Do not mark
this server as unauthenticated. See the official
[authentication limitations](https://developers.openai.com/plugins/deploy/submission#authentication-limitations).

IP restrictions apply to the address from which the client actually connects.
A cloud assistant may use its provider's outbound address. Change an allowlist
only through the account's authorized key-management flow.

## Use

Ask to show the documents in your hosted library, verify a quotation and page,
or assess the evidence for a manuscript paragraph. Uploads require an explicit
source-import request: PDF, DOCX, TXT or Markdown, at most 10 MiB. Sources remain
in hosted storage under your account; installation does not upload or synchronize
local files. Indexed text is machine extracted until independently reviewed.

Eight tools cover discovery, upload, reading, bibliography, quotation matching
and source context. There is no hosted local-path import, graph mutation,
whole-document audit, deletion or GitHub setup tool. Literal agreement and
similarity scores do not establish scientific support; the review skill records
the relevant context and limitations separately.

This delivery is separate from the existing local MCP and CLI-only plugin
folders. They remain available through their existing catalog entries. The
hosted OpenAI bundle uses the distinct `citation-audit-hosted` package identity
with the display name Citation Audit. The portal requires a new plugin when its
MCP server changes, so the existing local `citation-audit` submission is preserved.
The separate Claude delivery remains in `plugins/citation-audit-claude-hosted`.

See [Privacy](PRIVACY.md). Source code is distributed under [MIT](LICENSE).
Report software issues at the [public issue tracker](https://github.com/it-baron/citation-audit/issues),
without documents, credentials or other private material.
