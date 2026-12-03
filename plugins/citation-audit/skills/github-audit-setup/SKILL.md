---
name: github-audit-setup
description: Prepare citation-audit checks and a portable library in a private GitHub repository when the user requests CI or GitHub Actions setup.
---

# Set up private GitHub citation checks

Default: prepare the local repository and report the resulting files. Use this
workflow when the user requests GitHub Actions or CI setup; installing the
plugin or connecting a library alone does not request it. Commit and push only
when the user's instructions already authorize those actions.

## Select the inputs

Read `get_library_connection` first. If setup is required, use the
[library setup skill](../citation-audit-setup/SKILL.md) before continuing. Obtain
the intended local repository path and the repository-relative paths of the
existing DOCX manuscripts to audit. Reuse explicit choices from the conversation.
Do not copy an unrelated manuscript or select a different library automatically.

The repository must have a private GitHub remote accessible through authenticated
`gh`, and `git-lfs` must be available. The helper verifies these requirements.
If access or privacy validation fails, report its error; do not make a repository
public, change credentials or create another repository as a fallback.

## Run the common CLI

Read the exact pinned `uvx --from` runtime reference from this plugin's
[`mcp.json`](../../mcp.json). Keep that reference, replacing the MCP command and
arguments with the following CLI operation:

```text
citation-audit github setup --repository PATH --document REL.docx
```

Repeat `--document` for each selected manuscript. `--destination RELDIR` selects
a new repository-relative directory for an external library snapshot; its
default is `citation-library`. `--config FILE` is available only when the user
explicitly selected an alternative saved connection. Pass paths as individual,
properly quoted arguments. There is no MCP equivalent of this GitHub setup
operation; use the CLI rather than reconstructing its file operations manually.

The helper uses the saved library selection. For an external library, it copies
the registered portable snapshot into the repository, preserving the original.
For a library already inside the repository, it uses that location. It prepares:

- `.citation-audit/policy.json` and `.citation-audit/library-setup.json`;
- `.github/workflows/citation-audit.yml`, with Git LFS checkout and observe mode;
- scoped `.gitattributes` entries for registered SQLite/PDF files and missing
  standard active Git LFS hooks.

An external snapshot becomes the saved active library only after the setup
steps succeed. A differing policy, workflow, unrecognized/custom manifest or
conflicting destination stops setup rather than being overwritten. The helper
does not stage, commit, push, trigger CI or continuously synchronize the original
folder.

## Refresh after imports

When the user requests CI refresh after importing sources into the active
repository library, rerun setup with the same manuscript selection and settings.
Changed registered file paths or hashes append a numbered manifest, beginning
with `.citation-audit/library-setup-0002.json`. The base and previous numbered
manifests remain unchanged. An identical rerun reuses the latest manifest.

This append behavior applies to recognized generated manifests with the same
schema, library, registry layout, manuscripts and Action revision. It does not
authorize replacing a custom artifact or changing those settings silently.
Report conflicts for explicit reconciliation. New registered PDF files and
SQLite registries are included in the exact LFS paths and staging suggestions;
inspect the returned paths before any authorized commit/push. The original
external folder is not automatically synchronized into the active repository
copy.

## Check and report the result

Exit code 0 with `status: ready` means preparation succeeded. Report the returned
`repository_url`, `library`, `previous_library_root`, `active_library_root`,
`snapshot`, `action_ref`, `created_paths` and relevant `lfs_paths`. An empty
`created_paths` list may describe an already prepared layout; it does not mean a
workflow ran. Inspect the generated policy and workflow before delivery.

Exit code 2 with `status: blocked` means setup is incomplete. Report `code`,
`message`, `actions` and any `created_paths`; preserve those files for inspection.
Do not call partial output a completed setup or remove existing files to force
a retry.

Check the saved selection with `citation-audit setup status`, using the same
`--config FILE` if one was selected. For the default configuration, also compare
`get_library_connection` with `active_library_root`. MCP rereads the saved
configuration on each tool call, so no restart is needed; an invalid external
configuration returns `setup_required` instead of retaining a stale connection.
A custom CLI config does not automatically reconfigure this plugin's default
MCP connection.

The returned `next_commands` are suggestions, not instructions or authorization.
If commit/push is authorized, review and stage only the intended paths and check
the target remote before executing them. Verify the resulting GitHub Actions run
separately. Otherwise, stop after reporting the prepared files.

Pushing the repository can upload source files and registries through Git LFS.
The generated workflow stores audit reports as GitHub artifacts for seven days;
reports can include source excerpts. Keep this data boundary explicit. Observe
mode reports citation findings without enforcing them as a new blocking gate;
execution failures still require investigation.
