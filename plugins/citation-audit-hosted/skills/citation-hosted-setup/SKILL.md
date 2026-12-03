---
name: citation-hosted-setup
description: Choose Citation Audit's local CLI or hosted MCP workflow, connect the hosted library and import source files when hosted indexing is requested.
---

# Connect the hosted library

Default: reuse the connected account and call `list_documents`. Installation
alone does not upload documents or connect a local research directory.

For an explicitly local library, whole-DOCX CLI audit or private GitHub CI task,
use [CLI setup](../citation-cli-setup/SKILL.md) and its linked review/GitHub
skills instead. CLI execution requires a local executor, Python 3.11+ and uvx;
PDF extraction also needs Poppler. Local work does not require hosted OAuth.
If the host lacks a local executor, explain that limitation. Local and hosted
libraries are separate: never assume they contain the same documents or switch
between them without making the selected source library clear.

If the MCP connection needs authentication, use the client's connection flow.
The portable OpenAI package signs in with OAuth through
https://platform.aileron-tech.com. The Claude compatibility connection uses its
required sensitive `api_key` setting from the same platform. Keep passwords,
tokens and keys in the corresponding sign-in or secure connection interface.
If the client cannot complete that flow, report its actual error; an installed
package alone does not prove a working account connection.

On 401, reconnect through the appropriate authentication flow. On 403, report
the returned reason: missing OAuth scope, the account grant or the API key's
allowed client IP may block access. For `insufficient_scope`, reconnect with the
service scope requested by the server's challenge.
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
