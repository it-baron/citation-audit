---
name: citation-hosted-setup
description: Connect to the hosted Citation Audit library, inspect available documents and import source files when the user requests hosted indexing.
---

# Connect the hosted library

Default: reuse the connected account and call `list_documents`. Installation
alone does not upload documents or connect a local research directory.

If the MCP connection needs authentication, direct the user to the client's
secure connection settings for their Aileron API key from
https://platform.aileron-tech.com. Do not ask for a key in chat or place one in
commands, manuscript files or public issue reports. Claude uses its required
sensitive `api_key` setting; Codex requires a client that supports API-key MCP
connections. A portal or client without that setup cannot complete this
connection; report that limitation rather than choosing unauthenticated access.

On 401, the user must reconnect with a valid key. On 403, report the returned
reason: the platform grant or the key's allowed client IP may block access.
Cloud clients can connect from a provider address instead of the user's home
address. Do not relax IP restrictions or create a new paid subscription without
the user's request. On 503, report service unavailability or an operation already
in progress; do not loop through retries or substitute another account.

When the user requests a hosted source import, use `upload_document` with a
basename, original bytes encoded as base64, and known bibliographic metadata.
Supported files are PDF, DOCX, TXT and Markdown up to 10 MiB. Upload only the
authorized files; there is no directory synchronization or URL-download tool.
If the host cannot read the supplied file bytes, explain that limitation.
Retain returned document IDs. An existing SHA256 is reused without extraction.
Use `get_document` to inspect the result; machine extraction is not verified
transcription. Scanned PDFs need OCR before import, and complex files can exceed
resource limits below the upload size ceiling.

For quotation and claim checks, use the packaged
[source-grounded review skill](../source-grounded-review/SKILL.md). The hosted
server offers no local-path indexing, library switching, GitHub setup or deletion
tool. Preserve originals and report only the documents actually available.
