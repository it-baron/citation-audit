# Citation Audit plugin

Citation Audit connects Claude Code or Codex to a local citation library. Search
indexed passages, check quotations and page references, retrieve source context,
and review what a cited study supports. Literal matches and similarity scores
do not establish scientific support; the review skill keeps those judgments
separate and records the evidence used.

## Install and connect

The host needs local process execution and `uvx` on its executable path. The MCP
configuration uses a fixed citation-audit Git commit. On first launch, `uvx`
fetches that runtime and its Python dependencies; the plugin contains no papers,
databases, private paths or credentials.

For Claude Code, add the Git marketplace and install the plugin:

```sh
claude plugin marketplace add it-baron/citation-audit
claude plugin install citation-audit@citation-audit
```

Then ask: "Set up Citation Audit using my existing library" or "Create a new
empty citation library." The `citation-audit-setup` skill asks for the explicit
folder. It uses MCP setup tools and checks the resulting connection. The plugin
does not silently use the working directory. Use
`/citation-audit:citation-audit-setup` to invoke setup directly in Claude Code.

For Codex, use the marketplace in the plugin browser or install from the CLI:

```sh
codex plugin marketplace add it-baron/citation-audit
codex plugin add citation-audit@citation-audit
```

Run the plugin's Setup action or ask to connect a library. The portable manifest
declares the setup skill via `extensions.com.openai.onboardingSkill`.

Connecting an existing library validates its registries without re-extracting
sources. Creating a library initializes an empty destination and refuses a
nonempty one. Selection is saved in
`~/.config/citation-audit/connection.json`, shared by clients running as the same
local user. A successful MCP selection applies immediately. An empty library
needs a separately requested document import before it can return citations.

## Review a quotation or paragraph

Ask to check a quotation, including its cited publication and page, or to assess
a paragraph's claims. The `source-grounded-review` skill returns source passages,
identifiers, hashes and locators, and explains limits on the proposed inference.
Missing source context remains insufficient evidence. Imported text is machine
extracted until explicitly reviewed.

## Prepare GitHub Actions when requested

Ask to "Set up citation checks in this private GitHub repository" and identify
the local checkout and DOCX paths. The separate `github-audit-setup` skill runs
the same pinned runtime through the common CLI:

```text
citation-audit github setup --repository PATH --document REL.docx
```

Repeat `--document` for additional manuscripts. The helper needs the saved
library connection, authenticated `gh`, `git-lfs` and a private GitHub remote.
For a library outside the repository, it prepares a registered portable snapshot
under `citation-library/`, or another relative `--destination`. The original
library is preserved. If the library is already inside the repository, it uses
that location.

It prepares `.citation-audit/policy.json`, `.citation-audit/library-setup.json`
and `.github/workflows/citation-audit.yml`, plus Git LFS attributes and missing
standard hooks. The workflow checks out LFS data and runs audits in observe mode.
After successful external snapshot setup, the saved connection points to the
repository copy. `--config FILE` can select an explicit alternative saved
connection. Differing policies, workflows and unrecognized/custom manifests
are preserved and reported as conflicts.

After importing more sources into the active repository library, rerun setup
with the same manuscripts and settings. Changes to registered files or hashes
produce `.citation-audit/library-setup-0002.json`, then `0003`, and so on;
earlier manifests remain unchanged. An unchanged rerun reuses the latest
manifest. Setup extends the exact LFS paths and suggested staging commands for
the new sources and updated registries. It still refuses to overwrite a
differing policy, workflow or unrecognized/custom manifest. Changes to the
library identity, manuscript selection or Action revision require explicit
reconciliation. This is a requested refresh, not background synchronization of
the original external folder.

This command prepares files; it does not stage, commit, push or synchronize in
the background. Review its output and commit/push only when requested. A prepared
workflow is not a successful CI run. The runner receives the library only after
the required repository and LFS data are actually pushed. Reports are retained
as GitHub Actions artifacts for seven days and may contain quoted source text.

## Local execution boundaries

This package runs a local stdio MCP server. Claude Code and Codex need access to
the selected filesystem and runtime. It does not expose a remote HTTPS connector
or make local files available to a web-only session. Cowork compatibility depends
on the local session's runtime and filesystem access; it has not been validated
for this package. Native client setup permissions still apply.

Installation does not upload or synchronize a library. A local folder selection
alone cannot supply GitHub runner data; use the separately requested setup flow
above or explicitly provision the document, policy, registries and sources.

## Privacy and support

Library files stay in the selected local folder. Tool responses are passed to
the assistant and processed under its provider and client settings. Setup does
not authorize document imports, manuscript changes, uploads or Git pushes.
See [Privacy](PRIVACY.md) for storage and network details.

Report issues at the [public issue tracker](https://github.com/it-baron/citation-audit/issues).
Do not include private papers, library exports or credentials in issue reports.
This plugin is distributed under the [MIT license](LICENSE).
