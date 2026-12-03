# Citation Audit: local CLI and hosted MCP

Search an account-scoped source library, check literal quotations and page
locators, and retrieve surrounding evidence for scientific claim review.
The remote MCP endpoint is https://citation-audit.aileron-tech.com/mcp.
The same package includes local CLI skills for DOCX audits, source context and
private GitHub checks. No local MCP server, shell hook, personal library or
credential is bundled. CLI work requires a host with a local executor; the
hosted MCP works through the connected account.

## Local CLI

Use the [local setup skill](skills/citation-cli-setup/SKILL.md) with Python
3.11+ and `uvx`; PDF extraction also requires Poppler. The pinned launcher is:

```sh
uvx --from 'git+https://github.com/it-baron/citation-audit.git@7234835c0924b6d5fff7f1d8e659dcf952737cbb' citation-audit --help
```

Choose or create an explicit local library before importing authorized files.
The [CLI review skill](skills/citation-cli-review/SKILL.md) supports whole-DOCX
checks with new JSON/HTML reports and source-context retrieval. The
[GitHub skill](skills/citation-cli-github/SKILL.md) prepares requested private
CI checks with authenticated `gh` and Git LFS; preparation does not commit or
push. Local CLI operations do not require the hosted OAuth connection.

Local and hosted libraries are separate. Installation does not transfer sources
between them. When a client lacks local execution, use its hosted capabilities
or explain which CLI task needs a local executor; do not claim a local command ran.

## Connection

The portable OpenAI configuration in `mcp.json` uses OAuth through
https://platform.aileron-tech.com. Connect through the client's sign-in flow;
credentials are entered only on the platform's authentication page. The provided
public client `aileron-openai-citation-audit` uses authorization code with PKCE,
the `citation-audit:mcp` scope and `offline_access` for refresh. The exact portal
callback must be registered before a connection can complete. No client secret,
access token or static credential header is included in this package.

Claude's compatibility manifest retains a required sensitive `api_key`, mapped
to `X-Api-Key` by its explicitly referenced `mcp.claude.json`. Enter the key from
https://platform.aileron-tech.com in secure connection settings. The portable
OpenAI configuration uses OAuth independently of that compatibility manifest.
The separate Claude-only delivery is unchanged. The platform checks the account's
current grant on every request and API keys retain their per-key IP allowlists.
Administrator grants do not confer access to other accounts' documents.

API-key IP restrictions apply to the address from which the client actually connects.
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

This package combines CLI skills and the hosted MCP. The existing local MCP and
CLI-only plugin folders remain available through their catalog entries. The
hosted OpenAI bundle uses the distinct `citation-audit-hosted` package identity
with the display name Citation Audit. The portal requires a new plugin when its
MCP server changes, so the existing local `citation-audit` submission is preserved.
The separate Claude delivery remains in `plugins/citation-audit-claude-hosted`.

The package's review metadata contains five positive and three negative MCP
cases using [one synthetic PDF](assets/citation-review-synthetic.pdf). The
fixture is not a research publication. Protocol checks, assistant behavior,
catalog review and publication are distinct verification stages.
The [walkthrough](https://platform.aileron-tech.com/review/20261203/citation-audit-walkthrough.mp4)
shows the real browser playground using an API key and synthetic library data.
It is not a recording of an assistant conversation or the OAuth sign-in flow;
the dedicated reviewer OAuth protocol checks were performed separately.

See [Privacy](PRIVACY.md). Source code is distributed under [MIT](LICENSE).
Report software issues at the [public issue tracker](https://github.com/it-baron/citation-audit/issues),
without documents, credentials or other private material.
