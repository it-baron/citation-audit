---
name: citation-audit-setup
description: Connect an existing citation-audit library, create a new empty library, or resolve missing library configuration after installing the plugin.
---

# Connect a citation library

Default: use the citation-audit MCP setup tools. Keep library data in the folder
the user selects; installation does not select the current working directory,
import papers, or upload data.

1. Call `get_library_connection` with no arguments. If it reports `ready`, show
   the active `library_root` and `registry_data`. Reuse it unless the user asks
   to change the connection. A ready connection does not prove that documents
   have been indexed.
2. If setup is needed, ask whether to connect an existing library or create a
   new empty library, and obtain its explicit absolute folder path. Use a choice
   or path already provided in the conversation. A folder outside the current
   Git repository is valid. Do not select a suggested candidate without the
   user's choice.
3. Call `configure_library` with `mode` (`connect` or `create`) and
   `library_path`. For an existing library with a custom registry layout,
   include the user's absolute `policy_path` when provided. Connecting validates
   existing registries without extracting or importing documents. Creation
   requires an empty destination; a nonempty destination must not be cleared or
   reinterpreted as a new library.
4. Read `get_library_connection` again. Report success only when it is `ready`
   and identifies the chosen library. Use `list_documents` to check what is
   indexed; distinguish an empty library from a failed connection. Respect
   pagination or reported totals instead of treating one page as the full
   bibliography. Successful MCP configuration takes effect immediately.

The selection is saved locally in
`~/.config/citation-audit/connection.json`. Both clients use the same selection
when they run as the same local user. A failed switch preserves the previous
active connection: report the failure, do not claim the requested path became
active, and do not retry by creating another library. MCP rereads and validates
the saved configuration on each tool call. If that file is changed externally
to an invalid configuration, tools return `setup_required` rather than using
the previously active library.

## CLI fallback

Use the CLI only when the MCP setup tools are unavailable. Read this plugin's
[`mcp.json`](../../mcp.json) for the exact pinned `uvx --from` package reference.
Keep that reference and replace the MCP command and arguments with:

- `citation-audit setup status`
- `citation-audit setup connect PATH`, adding `--policy PATH` only when supplied
- `citation-audit setup create PATH`

Pass the chosen path as one properly quoted argument. The CLI also accepts
`--config FILE` for an explicitly selected alternative configuration. This
plugin launches MCP with the default configuration, so do not select a custom
CLI config and claim this plugin uses it. After CLI setup, call
`get_library_connection` and verify the returned active root before continuing;
the next tool call uses the updated default configuration without a restart.
Surface missing `uvx`, access errors or invalid registries without changing
unrelated client settings.

## Scope and next steps

Completing setup authorizes the selected connection or empty-library creation.
It does not authorize importing documents, editing manuscripts, uploading data,
committing files or pushing a repository. Perform those actions only when the
user has requested them. When setup succeeds, offer the next relevant task,
such as searching the existing bibliography or importing user-selected papers.

A GitHub Actions runner cannot access a folder on this computer. CI needs its
own accessible document, policy, registries and source files. When the user asks
to configure CI, follow the separate
[GitHub audit setup skill](../github-audit-setup/SKILL.md). Its CLI helper prepares
an explicitly selected private GitHub repository and a registered library
snapshot when needed. It does not commit, push or run background synchronization.
Do not invoke that workflow merely because local library setup succeeded.
