# Citation Audit CLI

A separate local-execution catalog package. The full MCP plugin remains at
`plugins/citation-audit`. This package declares no MCP transport.

Use the packaged skills to connect or create a local library, audit a DOCX,
retrieve source context by quotation ID, or prepare private GitHub checks.
It requires Python 3.11+, `uvx`, and Poppler for PDF extraction. GitHub setup
also requires authenticated `gh` and Git LFS.

Install from the GitHub marketplace in Claude Code:

```text
/plugin install citation-audit-cli --marketplace it-baron/citation-audit
```

All commands use this immutable public runtime:

```sh
uvx --from 'git+https://github.com/it-baron/citation-audit.git@1b2053211f1f94ffeb6713dcd1c11cae6f844026' citation-audit --help
```

Installation contains no documents and does not select or upload a library.
Catalog validation, approval and publication are separate from this package's
availability on GitHub. See [privacy](PRIVACY.md) and [license](LICENSE).
