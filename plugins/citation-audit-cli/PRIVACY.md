# Privacy

Citation Audit CLI executes on the computer providing the assistant's local
executor. Library selection is explicit. Documents and SQLite registries stay
in the selected folder; the connection file stores local paths. Installation
does not upload or import documents. Removing this plugin does not erase the
separate library or reports.

Requested CLI output and excerpts read by the assistant are available to the
assistant provider under the user's account settings. Local storage does not
mean that conversation text stays only on the computer. The uvx launcher
downloads the pinned software and dependencies; this is not a library upload.

When requested, GitHub setup validates a private repository through gh and
prepares a portable snapshot and CI configuration. It does not commit or push.
An authorized push can upload sources and registries through Git LFS. Audit
reports stored by the generated workflow for seven days can contain excerpts.
Those copies follow the destination's access controls and policies.

Manage local retention and backups yourself. Contact the
[issue tracker](https://github.com/it-baron/citation-audit/issues) without
attaching private documents or credentials. Software terms: [MIT](LICENSE).
