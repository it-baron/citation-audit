# Hosted plugin data handling

The hosted service is operated through Aileron's platform. This plugin connects
to https://citation-audit.aileron-tech.com using an API key supplied in the
assistant client's secure connection settings. No key is included in this package.

The service sends the key and trusted original client IP to the central platform
to check revocation, per-key IP restrictions and the account's access grant.
The citation adapter does not persist or log the raw key. This does not mean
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

Installation alone uploads nothing. There is no background folder synchronization,
automatic library export, or GitHub upload in this hosted plugin. The separate
local and CLI plugin packages have different storage behavior and their own
privacy descriptions.
