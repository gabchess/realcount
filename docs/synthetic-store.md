# Work with a synthetic store

Run commands from the repository root. Wherever an example uses `realcount`, use the executable in your virtual environment. On Windows this is `.\.venv\Scripts\realcount.exe`. On macOS and Linux use `.venv/bin/realcount`.

## Inspect the bundled file

`inspect` prints fixture counts and the two snapshots. To inspect one follower or search the full-text bio index, run:

```sh
realcount inspect
realcount explain synthetic-0461
realcount explain '@synthetic00000461' --json
realcount search-bios 'giveaway' --limit 5 --json
```

Each node and relationship in the bundled file carries `synthetic: true` and `provenance: realcount.synthetic.v1`. The `DemoMeta` node holds the seed, schema version and generator input digest. Read `AnalysisMeta` for the current scoring inputs and result digests. Each `FLAGGED.evidence` field holds the supporting observations as JSON.

## Recover an edited copy

Close other database clients. Run the recovery commands named in the error against the file you were inspecting. Keep the original `--database` argument on **every command**. A bare command uses the default store.

| What changed in the copy | Commands in order |
| --- | --- |
| A follower or bio changed, or the store uses an older analysis | `bios`, `cluster`, `protect`, `score` |
| Only avatar, cohort, follow-wave or handle-pattern links changed | `cluster`, `score` |
| Only protection inputs changed | `protect`, `score` |

For example, after a bio edit, enter the copy's full path at the PowerShell prompt without surrounding quotes. Stop at the first error.

```powershell
$database = (Resolve-Path -LiteralPath (Read-Host 'Full path to the edited copy')).Path
.\.venv\Scripts\realcount.exe bios --database "$database"
.\.venv\Scripts\realcount.exe cluster --database "$database"
.\.venv\Scripts\realcount.exe protect --database "$database"
.\.venv\Scripts\realcount.exe score --database "$database"
.\.venv\Scripts\realcount.exe report --database "$database" --json
```

On macOS or Linux, quote the literal file path in single quotes when setting `database`. Use `--database "$database"` on each command. Enter paths containing shell characters as data. Avoid pasting a filename into executable shell text.

Each refresh command commits its own transaction. If it fails, that command rolls back and earlier commits remain. Bio and protection refreshes keep independent annotations on retained records. If retirement would discard an extra property, label or external reference, read the record named in the error. Back up the copy, move the independent data off that obsolete record, then retry the failed command. Relate may update file bookkeeping after a writable connection closes.

`report` and `explain` open the file read-only. They check the saved scoring inputs and results, follower membership and managed flags, along with protection and any computed group or bio analysis. A store without group analysis reports it as uncomputed. An unchanged repeat score uses a read-only preflight.

In the dashboard, validation failures hide the audit results. Restore a supported synthetic store if the selected file is unreadable or unsupported. After recovery, choose **Reload store** to validate and clear unsaved selections. Reloading reads the file as it stands. An agent needs its own [snapshot validation and restart](agent-access.md#reopen-an-edited-synthetic-copy).

## Generate a separate demo

Choose a new filename. The generator computes bio templates and look-alike groups, records protection, then scores the followers. It prints timing and analysis metadata as JSON.

```sh
realcount demo --database data/example.rl
realcount report --database data/example.rl --json
```

The same seed reproduces logical observations. File bytes can differ across builds. A different seed requires a new destination or an explicit `--rebuild` against an identified synthetic demo. Rebuilding replaces that file, including local annotations and simulation history. Close all database clients first and keep a backup of anything you need. The generator stages the replacement beside its destination, refuses mixed or unknown provenance and excludes paths inside `data/live`. The application disables Relate telemetry before opening a database.

## Dashboard options

`ui` binds to `127.0.0.1` with Streamlit telemetry disabled. Pick a port between 1024 and 65535 if the default is occupied.

```sh
realcount ui --database data/realcount-demo.rl --port 8502
```

Open [the dashboard on port 8502](http://127.0.0.1:8502). Always use an extra copy for [review and simulation](demo-walkthrough.md#try-one-approval-on-a-copy).

## Inspect with Cypher

Install the [official Relate CLI](https://relatedb.ai/docs/get-started/install/), then run:

```sh
relate --version
relate telemetry off
relate -d data/realcount-demo.rl --read-only --mode envelope "MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN count(a) AS followers"
```

The query returns `2000`. This store was generated with Relate 1.4.0. Run `relate skill install --agent codex` to install the optional official Codex skill.

To read the stored evidence for every qualifying pair, including pairs outside a ring, run:

```sh
relate -d data/realcount-demo.rl --read-only --mode jsonl --max-rows 0 "MATCH (a:Account)-[p:LOOKS_LIKE {managed_by:'realcount.clustering'}]->(b:Account) RETURN a.id AS follower, b.id AS peer, p.family_count AS families, p.shared AS paths ORDER BY follower, peer"
```

To inspect the stored protection receipts for one follower, run:

```sh
relate -d data/realcount-demo.rl --read-only --mode jsonl "MATCH (:Account {id:'synthetic-0461'})-[p:PROTECTED_BY]->(r:Rule) RETURN r.code AS reason, p.evidence AS paths"
```

## Development

Install the test and dashboard extras in the virtual environment created during [setup](../README.md#setup-and-run). Run the full suite from the repository root.

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ui]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest
```

**macOS or Linux**

```sh
.venv/bin/python -m pip install -e '.[dev,ui]'
.venv/bin/python -m pip check
.venv/bin/python -m pytest
```

The [macOS workflow](../.github/workflows/synthetic-audit.yml) installs the package on Python 3.11 and reads the demo before running the tests. For a CLI-only install, use `python -m pip install -e .` with the virtual environment's Python.

Install gitleaks and enable the staged-secret check before committing changes.

```sh
git config core.hooksPath .githooks
```
