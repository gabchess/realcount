# Connect an agent to the demo

Relate 1.4.0 serves the bundled synthetic graph over local stdio. The agent can inspect the schema and query stored observations offline. [Six questions](../prompts/agent.md) · [Recorded answers](agent-example.md)

## Validate the file

Install RealCount and the official Relate CLI as described in the [setup instructions](../README.md#setup-and-run). From the repository root in PowerShell, select the committed demo and run the read-only report.

```powershell
$database = (Resolve-Path -LiteralPath 'data/realcount-demo.rl').Path
.\.venv\Scripts\realcount.exe report --database "$database" --json
```

Continue after the command exits successfully. The bundled report shows a denominator of 2,000. Group and bio questions require computed `rings` and `bios` sections. If either reads `"not computed"`, that analysis is unavailable.

MCP reads the snapshot opened at server startup. Raw Cypher does not run RealCount's Python freshness checks. For a changed synthetic copy, stop the reader, set `$database` to that copy's absolute path and validate it again. Use `realcount explain <account-id> --database <copy.rl> --json` to check an individual account's evidence. For simulation history on an edited copy, `realcount plan --database <copy.rl> --max 1` also checks the local decision and action records. If validation fails, close database clients and follow the recovery command in the error for that file. Before restarting MCP, check that its registered database path points to the file you just validated. Repeat the setup below if the path changed. Keep the file unchanged between validation and use. [Refresh commands](../README.md#setup-and-run)

## Register the stdio server in Codex

Set `$relate` to the installed executable's absolute path. On Windows, replace the example below with the path on your machine.

```powershell
$relate = (Resolve-Path -LiteralPath 'C:/path/to/relate.exe').Path
codex mcp add realcount --env DO_NOT_TRACK=1 -- "$relate" serve --database "$database" --mcp stdio --read-only --query-timeout-secs 3 --query-timeout-max-secs 3
codex mcp get realcount --json
```

This registers a server named `realcount` in the current Codex profile. Check the `stdio` transport and the absolute executable path. The complete database path must occupy one argument. The two timeout options set a three-second default and ceiling for each query. If you configure Codex through TOML, substitute both absolute paths in the [equivalent server entry](../codex-mcp.example.toml).

Open a new Codex session in the repository. The server lists `get_schema` and `read_cypher`. Its read-only setting applies to this server. Shell access and other host tools have their own permissions.

## Run a question

Open [the questions](../prompts/agent.md) and give one to the agent with its linked query files. For a direct MCP call, send the file text in `read_cypher.statement`. Seven files take an empty parameter object. These two use a string value in `parameters`.

| Query | Example parameters for the bundled demo |
| --- | --- |
| [Account flags](../queries/account-flags.cypher) | `{"account_id":"synthetic-0461"}` |
| [Group members](../queries/group-members.cypher) | `{"group_id":"ring-0108e7678b5d8b2e58b5cbd0529289ab1c02dfa2eafd166f10d8777a448f9eb2"}` |

For a different group, pass the `group_id` returned by [largest group](../queries/largest-group.cypher). Relate returns a JSON envelope inside the MCP text result. Its `rows` field contains the observations. An empty array means the query completed with no matching rows.
