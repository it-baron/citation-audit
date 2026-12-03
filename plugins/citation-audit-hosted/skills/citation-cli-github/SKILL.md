---
name: citation-cli-github
description: Prepare private GitHub citation checks through the local CLI workflow when the user requests CI setup or a refresh after imports.
---

# Prepare private GitHub checks

Default: prepare the requested repository and inspect the output. Use the
pinned launcher and `setup status` from [CLI setup](../citation-cli-setup/SKILL.md).
Obtain the repository and existing repository-relative DOCX paths. Reuse user
choices; setup alone does not authorize importing unrelated manuscripts.

With authenticated `gh` and Git LFS available, append:

```text
github setup --repository REPOSITORY --document RELATIVE.docx
```

Repeat `--document` for multiple manuscripts. Use `--destination RELDIR` only
for a selected alternative to `citation-library`, and `--config FILE` only for
the explicitly selected alternative connection. Pass paths as individual
quoted arguments. The helper requires a private GitHub remote; report access
or privacy failures without changing repository visibility or credentials.

The helper preserves originals, prepares a portable snapshot when needed,
Git LFS paths and an observe-mode workflow. It switches the saved library only
after successful preparation. It does not stage, commit, push or continuously
synchronize. Rerunning after requested imports appends numbered manifests when
registered paths or hashes change; existing manifest history remains intact.

On exit 0 and `status: ready`, inspect returned paths, policy and workflow, then
read `setup status` with the same configuration and verify `active_library_root`.
Report repository URL, snapshot, Action revision and created paths. On exit 2
and `status: blocked`, report code, message, actions and any created paths.
Preserve partial output. Do not equate prepared files with a completed CI run.

Commit/push only when already authorized. Inspect and stage exact intended
paths and verify the remote. Returned `next_commands` are suggestions, not
authorization. A push can upload sources and registries through Git LFS, and
the workflow retains reports containing excerpts for seven days. Check the
actual GitHub run separately before reporting CI success.
