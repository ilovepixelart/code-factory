# MCP connections in Factory

## Recommendation

Use a built-in Atlassian connection for Jira and Confluence, and a separate
**Add server** action for custom endpoints. Keep the distinction visible.
The Atlassian button knows the issuer, intended operations, and shape of a
ticket link. With a custom server the owner supplies a new destination and
decides whether to trust each operation.

One click starts sign-in. Atlassian controls account selection, consent,
organization policy and any MFA. A successful tool listing does not prove
that a particular issue can be read. Finish setup by previewing a known
issue and a known page.

## What the reference products do

| Decision | Evidence | Factory behavior |
| --- | --- | --- |
| Built-in connector or custom server | [Claude’s custom connector instructions](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) separate registering an endpoint from authenticating a user. | Connect Jira has a fixed destination. Add server takes a name and the full MCP endpoint. |
| Who authorizes actions | [Claude’s permission controls](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities) distinguish automatic, prompted and blocked operations. | The Atlassian bridge exposes two document reads. Only an exact repository and agent grant enables a custom tool in runs. |
| Where a connection runs | [Claude Code’s MCP documentation](https://code.claude.com/docs/en/mcp) treats local processes, HTTP servers and project configuration separately. | The Factory host makes outbound requests. The browser starts consent and renders results. Local tools require an installed Docker image selected by immutable ID. |
| Which tools enter the prompt | [Anthropic’s MCP analysis](https://www.anthropic.com/engineering/code-execution-with-mcp) shows how loading many schemas and intermediate results can dominate input size. | A single run tool lists grants and loads an individual schema on demand. An added server contributes no new tool descriptions to agent prompts. |

## Connect Jira and Confluence

1. On the Mac running Factory, open **Agents → MCP → Connect Jira**.
2. Check the Atlassian account and requested permissions in the consent screen.
   Factory requests identity, offline refresh and read access for Jira and
   Confluence. Cancel if the account or permissions are unexpected.
3. Return to the same browser tab. One permitted site is selected automatically.
   If several sites are authorized, Factory uses the saved Jira site URL when it matches.
   Otherwise, choose one of the authorized sites. An installation configured
   with `CODE_FACTORY_ATLASSIAN_SITE` continues to restrict selection.
4. Test the connection. Preview a canonical URL such as
   `https://acme.atlassian.net/browse/ENG-42` or
   `https://acme.atlassian.net/wiki/spaces/ENG/pages/1234/Plan`.
5. Keep agent access off unless a repository needs it. The existing
   `CODE_FACTORY_ATLASSIAN_REPOSITORY` setting permits reads only for matching
   links in the current ticket's description or source. Anyone who can place
   a link there can influence what the authorized account reads.

**Disconnect** forgets the local OAuth grant. Separately configured API tokens
remain available. To withdraw access at the provider, remove the application
in Atlassian as well. Connecting does not enable issue intake, create tickets,
or synchronize data in the background.

### Why this flow

Atlassian [documents a specific failure mode](https://support.atlassian.com/rovo/kb/rovo-mcp-tool-execution-fails-with-generic-error-during-oauth-authentication/)
where a generic OAuth connection lists tools but fails during execution.
Factory uses the MCP server's [protected resource metadata](https://mcp.atlassian.com/.well-known/oauth-protected-resource/v2/mcp)
and the referenced Atlassian authorization server. It registers a public
client dynamically and uses authorization code with S256 PKCE. The verifier
stays in the board process. The initiating browser tab and the server both
check state. Sign-in expires after five minutes, a restart, or a newer attempt.

This is a local board integration. Use the browser on the same machine as
Factory. [Atlassian's allowed domains](https://support.atlassian.com/security-and-access-policies/docs/available-atlassian-mcp-server-domains/)
can restrict loopback callbacks. [RFC 8252](https://datatracker.ietf.org/doc/html/rfc8252)
describes this callback pattern. Remote hosting needs a separately registered
HTTPS callback and per-user identity handling.

After consent Factory calls `getAccessibleAtlassianResources`. The only
document operations are `getJiraIssue` and `getConfluenceContent`. See
[Atlassian's tool and permission groups](https://support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/).
Access and refresh tokens use the OS keyring. Unlock the keyring before
connecting. For unattended installations without a usable keyring, use
[manual API token setup](quickstart.md#read-jira-and-confluence-through-mcp).
Revoked or expired refresh credentials require reconnecting. A shared
deployment should coordinate refresh across workers before using rotating
tokens from multiple processes.

## Add a custom server

Open **Agents → MCP → Add server**. Enter a name and the exact public HTTPS
Streamable HTTP URL. For a public example use
[Microsoft Learn](https://learn.microsoft.com/training/support/mcp) at
`https://learn.microsoft.com/api/mcp`. Save and inspect the tool names. If a
server needs bearer authentication, run the credential command shown for
that server on the Factory host, then inspect again. The UI shows the key
name only. Removing the server keeps this separately managed credential.

With the default settings, select a tool, read its schema, enter a JSON object, and review the destination
before confirming. For example, select `microsoft_docs_search` and enter
`{"query":"Azure Database for PostgreSQL"}`. The remote operator receives
the arguments. Never send passwords or private ticket text to a server that
has not been approved to receive them. A tool can modify external data.
Cancelling the confirmation sends no tool call.

| Boundary | Current behavior | Reason |
| --- | --- | --- |
| Network | Public HTTPS on the default port, no redirects, embedded credentials, query strings or fragments. Resolve and check addresses again at connection time. Preserve TLS hostname verification. | A server URL must not grant access to local services, private networks or cloud metadata. |
| Identity | A different credential name for each endpoint and installation. No Atlassian token forwarding. | An unrelated server must never acquire another provider's bearer token. |
| Execution | Owner-only setup, confirmation by default and a fingerprint check before delegated execution. | Tool descriptions, annotations, schemas and replies come from the remote server. Treat them as untrusted content. |
| Limits | First 100 tools displayed, schema preview up to 4,000 characters, result up to 12,000 characters and a configurable call timeout (25 seconds by default). | Bound the UI. These display limits do not limit every byte received over the network. |

These decisions follow [MCP authorization guidance](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
and [MCP security best practices](https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices).
The fixed Atlassian client is provider-specific. Generic OAuth discovery for
arbitrary servers would need separate issuer trust, audience validation and
redirect checks at each step. This version supports public and bearer-auth
custom servers only.

## What to measure before broadening access

| Question | Measure |
| --- | --- |
| Can a new user get to a real result? | Count sign-in starts, successful consent returns, site selections and first successful previews. Track median time to the first preview. Separate owner cancellation from provider failure. |
| Can Factory reconnect reliably? | Test a cold restart, expired token, rotating refresh token, revoked grant, denied site and denied document. Record refresh success and latency by provider. |
| Does adding tools affect prompts? | Compare the same ticket and model with zero, one and ten configured servers. Record input tokens, tool-schema tokens, result size and task success. Owner-only servers should leave agent tool listings unchanged. |
| Is delegation safe? | Require zero successful cross-repository reads, unapproved writes, wrong-site calls or credential disclosures. Exercise a changed schema, private destination and cancelled approval. |

## Delegate a specific tool

Open **Inspect tools**, choose a tool and review its schema. **Ask each time**
prompts the owner in the board. **Block** denies calls. **Always allow** skips
the prompt. Leave both fields blank for owner access only. To grant access
to runs, enter one exact repository and agent name. Saving replaces the
previous pair for this tool. The grant covers every argument combination
the server accepts, including writes, across tickets in that repository.

The run uses `run_mcp_tool` without arguments to list grants, with a server
ID and tool name to inspect, and with an arguments object to call. A changed
name, description or input schema requires fresh review. Revoke access by
saving **Block**. Removing a server clears its rules and usage totals.

## Local stdio

Add a trusted installed image as `docker://sha256:` followed by its full
64-character lowercase ID. Inspecting starts the image. Factory uses its
default command, a non-root user, a read-only root filesystem, a temporary
scratch directory and CPU, process and memory limits. It disables network
access, host mounts and image pulling. Each request starts a fresh container.
The image must work without host credentials or persistent state.

## Read usage

Inspect a server to see request and failure counts and mean elapsed time.
Discovery counts as a request. The result estimate divides returned text
length by four. Enter a price per million input tokens to estimate the cost
of including every result in a prompt. Language, tokenizer and actual prompt
assembly affect billed usage. The counters retain neither payloads nor keys.

## Configure server cards

Each server has a separate card. **Configure** changes its name and timeout
(1 to 120 seconds, default 25). **Disable** blocks new discoveries and calls,
including agent calls, while preserving rules and credentials. It cannot
undo a call already dispatched. Add another card to change the destination.

Under **Add server**, select a preset, enter a public HTTPS endpoint or
choose **Docker stdio** and enter a local image ID. **JSON** accepts a
single Factory configuration such as the following.

```json
{
  "name": "Team docs",
  "url": "https://docs.example.org/mcp",
  "enabled": false,
  "timeout_seconds": 30
}
```

Omitting `enabled` enables discovery immediately on save. A disabled server
stays idle until enabled and inspected. Factory rejects unknown JSON keys,
including tokens, commands and environment variables.

### How other clients approach configuration

[Claude connectors](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities)
put permissions and authentication on the connection.
[Claude Code](https://code.claude.com/docs/en/mcp) adds local, project and
user configuration scopes and tool search. [Codex](https://developers.openai.com/codex/mcp)
shares host settings across clients and exposes transport choice and authentication
state. Its [connection manager](https://github.com/openai/codex/blob/main/codex-rs/codex-mcp/src/connection_manager.rs)
separates startup, status and the tool catalog. Factory distinguishes saved
configuration from discovery. A card marked **Enabled** has permission to connect.
**Inspect tools** tests discovery. Only a successful call verifies a particular operation.
