# Citation Audit for Claude

Search an account-scoped hosted source library, check literal quotations and
page locators, and retrieve surrounding evidence for scientific claim review.
The remote MCP endpoint is https://citation-audit.aileron-tech.com/mcp.

## Connect

Get an API key from https://platform.aileron-tech.com and enter it in Claude's
secure plugin setting named `api_key`. The setting is required and sensitive;
the declared HTTP MCP sends it as `X-Api-Key`. Never paste a key into chat or a
public issue. No credential, executable, local MCP server or hook is bundled.

The platform checks the key, its IP allowlist and current access grant on each
request. Cloud clients may connect from a provider address instead of the user's
home address. Change allowlists only through authorized account management.
An administrator grant does not provide access to other accounts' documents.

## Use

Ask to show your library, verify a quotation and page, or assess the evidence for
a manuscript paragraph. Source uploads require a requested hosted import: PDF,
DOCX, TXT or Markdown, at most 10 MiB. Installation alone uploads nothing and
does not synchronize local folders. Uploaded sources remain in hosted storage;
indexed text is machine extracted until independently reviewed.

Eight tools support upload, discovery, reading, bibliography, quotation matching
and source context. There is no remote local-path import, graph mutation,
whole-document audit, deletion or GitHub setup tool. Literal agreement and
similarity scores are not scientific proof; the review skill records the
relevant context and limitations separately.

This folder is the Claude-specific delivery. It contains the declared Claude
manifest and one MCP configuration. The portable OpenAI package is maintained
separately in `plugins/citation-audit-hosted`; existing local and CLI packages
and catalog entries are preserved.

See [Privacy](PRIVACY.md) for retained document data. Source code is distributed
under [MIT](LICENSE). Report software issues at the
[public issue tracker](https://github.com/it-baron/citation-audit/issues), without
private documents or credentials.
