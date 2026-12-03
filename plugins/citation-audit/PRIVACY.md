# Privacy

Citation Audit runs on the computer that hosts its stdio MCP process. The plugin
does not include a research library. The user explicitly selects an existing
library or creates an empty one. The connection file stores local paths at
`~/.config/citation-audit/connection.json`; source documents and SQLite registries
remain in the selected library folder.

The MCP tools return requested source passages, bibliography and audit results
to the assistant. Those responses are available to the assistant provider under
the user's client, workspace and account settings. Local storage does not mean
that text returned in an assistant conversation remains only on the computer.

The `uvx` launcher downloads the pinned runtime from GitHub and resolves its
Python dependencies when needed. This is a software download, not a library
upload. A separately requested import from a URL contacts that source. The plugin
does not implement automatic upload or synchronization to GitHub or another
library service.

When explicitly requested, `citation-audit github setup` validates a private
GitHub repository through `gh`, prepares local CI files and copies a registered
external library snapshot into that repository. It preserves the original and
switches the saved connection to the repository copy after successful setup.
The helper does not commit or push. A subsequent user-authorized Git push can
upload the snapshot, including sources and SQLite registries, through Git LFS.
The generated workflow stores audit reports as GitHub artifacts for seven days;
those reports may include source excerpts. Repository collaborators and GitHub
process those copies under the repository's access controls and service terms.

Local libraries and the connection file remain under the user's control. This
package has no automatic retention or deletion job. Removing a client plugin
does not instruct Citation Audit to erase the separate library folder. Keep
backups and manage any shared copies according to their destination's policies.

For questions, use the [project issue tracker](https://github.com/it-baron/citation-audit/issues)
without attaching private data or credentials. The [MIT license](LICENSE)
describes the software terms.
