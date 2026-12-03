---
name: citation-cli-setup
description: Connect or create a local Citation Audit library through the local CLI workflow, or diagnose its missing connection.
---

# Connect a local library

Use this workflow for local files and libraries when the host provides a local
executor. For an explicitly hosted library, use the
[hosted setup skill](../citation-hosted-setup/SKILL.md); these libraries do not
synchronize. Do not substitute a hosted upload for unavailable local execution.

Default: use the CLI and the user's explicit library choice. Every command in
this local workflow starts with:

```sh
uvx --from 'git+https://github.com/it-baron/citation-audit.git@7234835c0924b6d5fff7f1d8e659dcf952737cbb' citation-audit
```

Append `setup status` first. If ready, report and reuse `library_root` and
`registry_data`. Readiness means a valid connection, not an indexed corpus.
If setup is needed, obtain the create/connect choice and absolute folder from
the user, reusing choices already supplied. Then append one of:

```text
setup connect PATH
setup create PATH
```

Quote paths as individual arguments. For an existing library with a custom
layout, use `setup connect PATH --policy POLICY` when explicitly provided.
Read `setup status` again and check the returned root. A failed operation
preserves the prior selection; report it without clearing a folder or silently
creating another library. Missing uvx or Poppler requires setup of that tool,
not an invented executable or a change to the user's library.

The default configuration is `~/.config/citation-audit/connection.json`.
`--config FILE` is available on each setup subcommand only for an explicitly
chosen alternative; use the same configuration in subsequent setup and GitHub
commands. Document/context commands take the returned root through `--library`
and the selected policy through `--policy` when needed.

Connection or creation does not authorize imports, edits, uploads or Git pushes.
When import is requested, use `import DOCUMENT --library LIBRARY` with optional
`--title`, `--authors`, `--year`, `--doi`. It preserves bytes and labels passages
as machine-extracted. For a requested audit use the
[review skill](../citation-cli-review/SKILL.md); for requested CI setup use
[GitHub setup](../citation-cli-github/SKILL.md).
