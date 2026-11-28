# RealCount

Build an offline follower graph from 2,000 synthetic accounts in one Relate file.

## Use case

RealCount is an audience review prototype for creators who want to inspect follower relationships. This first slice supplies reproducible data for developing those checks, including shared profile features and post engagement. Mutual follows provide another relationship to inspect.

The working commands generate and inspect fixtures. Scoring, group detection, protection rules, reports, UI, MCP configuration and X integration are future work. The project does not yet classify or remove followers.

## How it uses Relate

- Mode: single file.
- Why this mode: the committed demo can be opened locally without a database server or account.
- What the graph models: `Me` and `Account` nodes, follower edges, shared `Avatar` and `Cohort` features, synthetic `FollowWave` buckets, `Pattern` and `Template` fixtures, creator posts, engagement, an allowlist and two snapshots.

### Fixture composition

The seed is `20261128`; the reference time is frozen at `2026-11-28T12:00:00Z`.

| Primary fixture | Accounts | Share |
| --- | ---: | ---: |
| Active | 1,460 | 73% |
| Dormant with an observed last post older than 90 days | 300 | 15% |
| Low-signal singles | 160 | 8% |
| Planted look-alike groups, sized 40, 25 and 15 | 80 | 4% |
| Total | 2,000 | 100% |

The active cohort fills the remainder. Engagement overlaps these cohorts: 60 accounts each engage with four synthetic creator posts. Five of those fans belong to the planted avatar group. The graph also has 20 mutuals and 12 verified fixtures. An allowlist includes 8 accounts.

Twenty low-signal singles have unknown last-post data. Their dates stay null. `fixture_kind`, `planted_group` and other fixture properties record generator ground truth. Analysis code must calculate its own results; this slice creates no `Ring`, `FLAGGED` or `PROTECTED_BY` results.

Normal accounts have unique avatar and observation-bucket identifiers. Generic handles and ordinary bios do not create shared `Pattern` or `Template` nodes. This keeps common benign features from connecting every account under a future two-feature rule. Follow waves are synthetic observation buckets; they do not assert real follow timestamps. The previous snapshot contains 1,900 accounts, and the current snapshot contains all 2,000.

### Relate capabilities used

The application uses parameterized Cypher, batched writes in a transaction, a uniqueness constraint and read-only queries against a persisted `.rl` store. All application Cypher lives in `realcount/graph.py`. The pure generator in `realcount/demo_data.py` performs no I/O.

### Tools and AI use

Runtime dependencies are Python, `relate-db==1.4.0` and Typer. Tests use pytest. The optional official Relate CLI can query the committed store.

Perplexity Computer supported the initial research. OpenAI Codex assisted with the code and its tests, and drafted this README. The generated accounts are fictional fixtures for development. This prototype makes no claim to identify bots or improve reach. X policy compliance has not been established.

## Setup and run

Use Python 3.11 or newer. Run these commands from the repository root.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\realcount.exe demo
.\.venv\Scripts\realcount.exe inspect
.\.venv\Scripts\python.exe -m pytest
```

macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/realcount demo
.venv/bin/realcount inspect
.venv/bin/python -m pytest
```

`demo` prints the destination and logical digest, with elapsed seconds for the operation. A fresh clone already includes the default store, so this command reuses it. `inspect` prints follower and fixture counts. The application disables Relate telemetry before opening a database. macOS and Linux execution has not been verified.

To generate a new copy or deliberately rebuild the identified demo:

```sh
realcount demo --database data/example.rl
realcount demo --rebuild
python scripts/make_demo.py --database data/another-example.rl
```

Use the executable paths above if the virtual environment is not activated. Different seeds require a new destination or `--rebuild`. Generation refuses arbitrary existing databases and any path inside `data/live`. Replacement is staged in the destination directory before the final file move. Close other database clients before rebuilding.

### Optional CLI inspection

Install the [official Relate CLI](https://relatedb.ai/docs/get-started/install/), then run:

```sh
relate --version
relate telemetry off
relate -d data/realcount-demo.rl --read-only --mode envelope "MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN count(a) AS followers"
```

The query returns `2000`. This store was generated with Relate 1.4.0. Run `relate skill install --agent codex` to install the optional official Codex skill.

### Contributing

Install gitleaks, then enable the commit hook:

```sh
git config core.hooksPath .githooks
```

The hook scans staged changes for secrets and refuses commits if gitleaks is unavailable. Run `python -m pytest` before committing a code change.

## Where the data lives

`data/realcount-demo.rl` is the committed synthetic store. Every node and relationship carries `synthetic: true` and `provenance: realcount.synthetic.v1`. A `DemoMeta` node records the seed, schema version and digest of the logical generator inputs.

The same seed reproduces the logical data; database bytes can differ between builds. Synthetic identifiers are labels only. The generator fetches no names, avatars or profile URLs and uses no real account data. `data/live/` is reserved and ignored by Git; live data support is future work.

Licensed under Apache-2.0. See [LICENSE](LICENSE).
