# Hosted plugin data handling

The hosted service is operated through Aileron's platform. This plugin connects
to https://citation-audit.aileron-tech.com using OAuth for the portable OpenAI
connection or an API key for the Claude compatibility connection. Authentication
takes place in the platform's sign-in flow or the client's secure connection
settings; no credential is included in this package.

The service sends the selected credential and trusted original client IP to the
central platform to check revocation, OAuth resource/scope or per-key IP
restrictions, and the account's access grant. The citation adapter does not
persist or log the raw credential. This does not mean
that the assistant provider, gateway or central account service has no logs;
their own settings and policies govern those systems.

When the user authorizes an upload, original document bytes, supplied bibliography,
extracted passages, source hashes and locators are retained in the account's
hosted library. Documents can contain personal or confidential information.
The service has no automatic retention expiry and no deletion tool in its MCP
surface. Do not describe this storage as temporary or as data that is not retained.
Contact the platform operator through the account support channel for storage
requests; never attach private documents to a public software issue.

Tool responses, including retrieved excerpts and metadata, are delivered to the
assistant client and may be processed or retained by its provider. Source files
require account authorization and are not published as public downloads. Access
is account scoped; an administrator entitlement does not bypass that boundary.

Installation alone uploads nothing. There is no background folder synchronization
or automatic library export. The bundled CLI skills execute on the computer
providing the assistant's local executor. Library selection is explicit; local
documents and SQLite registries stay in that folder, and the connection file
records local paths. Removing the plugin does not erase those libraries or
reports. Local and hosted libraries are not synchronized.

The CLI launcher downloads pinned software and dependencies. Requested CLI
output and excerpts read by the assistant can reach its provider under the
user's account settings; local storage does not imply local-only conversation
processing. Requested GitHub setup prepares a private repository snapshot and
workflow without committing or pushing. A separately authorized push can upload
sources and registries through Git LFS; the generated workflow retains reports,
which may contain excerpts, for seven days. These copies follow the destination's
access controls and retention settings.
