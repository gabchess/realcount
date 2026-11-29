# Connect an agent to the demo

Relate 1.4.0 serves the bundled synthetic graph over local stdio. Schema inspection and queries run on your machine. When you use Codex with a hosted model, the model receives the tool results over the network. [Six questions](../prompts/agent.md) · [Recorded answers](agent-example.md)

## Validate the file

Install [RealCount](../README.md#setup-and-run) and the [official Relate CLI](synthetic-store.md#inspect-with-cypher). From the repository root in PowerShell, select the committed demo and run the read-only report.

```powershell
$database = (Resolve-Path -LiteralPath 'data/realcount-demo.rl').Path
.\.venv\Scripts\realcount.exe report --database "$database" --json
```

Continue after the command exits successfully. The bundled report shows a denominator of 2,000. Group and bio questions require computed `rings` and `bios` sections. If either reads `"not computed"`, that analysis is unavailable.

### Reopen an edited synthetic copy

MCP reads the snapshot opened at server startup. Raw Cypher skips RealCount's Python freshness checks. Keep the copy unchanged between validation and use.

1. Stop the MCP reader before checking the edited copy.
2. Select the copy. At the prompt, enter its full path without surrounding quotes.

   ```powershell
   $database = (Resolve-Path -LiteralPath (Read-Host 'Full path to the edited copy')).Path
   ```

3. Validate the saved analysis.

   ```powershell
   .\.venv\Scripts\realcount.exe report --database "$database" --json
   ```

4. For an individual account, check its evidence. Replace `synthetic-0461` with the ID you want to inspect.

   ```powershell
   .\.venv\Scripts\realcount.exe explain synthetic-0461 --database "$database" --json
   ```

5. For simulation history, check the local decision and action records.

   ```powershell
   .\.venv\Scripts\realcount.exe plan --database "$database" --max 1
   ```

6. If a check fails, recover the copy before continuing.
   1. Close all database clients.
   2. Run the recovery command from the error against this copy. [Refresh commands](synthetic-store.md#recover-an-edited-copy)
   3. Repeat the checks starting at step 3.
7. Check the registered `--database` path with `codex mcp get realcount --json`.
8. If the path differs from `$database`, update the [server registration](#register-the-stdio-server-in-codex) to use the validated copy.
9. Open a new Codex session in the repository to read that snapshot.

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
