# Environment settings

Settings are `CODE_FACTORY_*` variables, read from the process environment and the env files of the
working directory: `.env`, then `.env.<name>` when `CODE_FACTORY_ENV=<name>`, then `.env.local`
(git ignores it; the database URL with its password goes there). The process environment outranks
every file. Every setting with its default is in [.env.example](../../.env.example); the source is
`src/code_factory/platform/config.py`. A database URL that names a user and no password takes it
from the keychain item `code-factory-postgres`. A tracked repository's own settings live in its
`.code-factory/config.toml`: [docs/reference/config.md](config.md).

| Variable | Default | Meaning |
|---|---|---|
| `CODE_FACTORY_DATABASE_URL` | none, required | `postgresql+asyncpg://` URL of the database |
| `CODE_FACTORY_HOST` | `127.0.0.1` | address the server binds |
| `CODE_FACTORY_PORT` | `4000` | port the server binds; `0` takes a free one and prints it |
| `CODE_FACTORY_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `CODE_FACTORY_OPEN` | `True` | whether `serve` opens the browser signed in (on a terminal only) |
| `CODE_FACTORY_ATLASSIAN_SITE` | `` | Optional site restriction overriding the Jira site URL in Agents → MCP for [MCP reads](../quickstart.md#read-jira-and-confluence-through-mcp) |
| `CODE_FACTORY_ATLASSIAN_REPOSITORY` | `` | Repository allowed to fetch ticket links. Empty restricts access to owners. |
| `CODE_FACTORY_ATLASSIAN_EMAIL` | `` | Personal token email. Empty selects bearer authentication. |
| `CODE_FACTORY_FACTORY_ID` | `` | Stable, unique installation name for local checkouts, runs, previews and permission waiters. Empty preserves single-owner installations and their existing rows. |
| `CODE_FACTORY_DB_SCHEMA` | `public` | schema every table lives in (the browser tests give each server its own) |
| `CODE_FACTORY_WORKSPACE_PEER_PORT` | `0` | port of the other local workspace, zero disables the sidebar switcher |
| `CODE_FACTORY_DB_POOL_SIZE` | `10` | connections kept in the pool |
| `CODE_FACTORY_DB_MAX_OVERFLOW` | `5` | connections allowed beyond the pool |
| `CODE_FACTORY_DB_POOL_TIMEOUT_S` | `10.0` | seconds to wait for a pooled connection |
| `CODE_FACTORY_DB_POOL_RECYCLE_S` | `1800` | seconds after which a connection is replaced |
| `CODE_FACTORY_READY_TIMEOUT_S` | `2.0` | seconds `/api/ready` waits for the database |
| `CODE_FACTORY_SCHEMA_CHECK_TIMEOUT_S` | `5.0` | seconds the startup schema check waits before reporting the database busy |
| `CODE_FACTORY_SHUTDOWN_TIMEOUT_S` | `10` | seconds the server waits for open requests on shutdown |
| `CODE_FACTORY_STATE_DIR` | `~/.local/state/code-factory` | absolute folder for what is not in the database: run logs, the session spool, check logs and caches |
| `CODE_FACTORY_RELEASES_DIR` | `~/.local/share/code-factory/releases` | absolute folder of the unpacked releases a deploy switches between |
| `CODE_FACTORY_RUN_DIR` | `$XDG_RUNTIME_DIR/code-factory` | absolute folder for a served board's sockets and log (`code-factory-<uid>` in the temporary folder, `$TMPDIR`, when `XDG_RUNTIME_DIR` is unset) |
| `CODE_FACTORY_STOP_AT_EOF` | `False` | end the served board when its standard input closes |
| `CODE_FACTORY_BROKER_CALL_TIMEOUT_S` | `15.0` | seconds a key broker call to a provider may take |
| `CODE_FACTORY_BROKER_SWEEP_INTERVAL_S` | `30.0` | seconds between sweeps of the broker's run keys |
| `CODE_FACTORY_BROKER_READ_TIMEOUT_S` | `600.0` | seconds the broker waits for a provider's answer to stream |
| `CODE_FACTORY_BROKER_MAX_BODY_MIB` | `32` | largest request body the broker forwards, in MiB |
