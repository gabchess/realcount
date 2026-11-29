# RealCount

RealCount shows which followers look alike and which ones interacted with a creator's posts, using 2,000 fictional X accounts in one local graph.

## Use case

A follower with a default photo and eight digits in its username looks like 39 others in the demo. Open its account to see the reply it left on the creator's post. That reply helps explain why RealCount protects this follower. You can practice reviewing another account on a copy of the graph.

## How it uses Relate

RealCount uses **single file** mode. A fresh clone includes the whole audit, so you can inspect it without starting a database server or signing in to X.

Two followers can link to the same profile photo or handle pattern. RealCount uses shared features to find look-alike groups. A like connects a follower to a post. The graph records who wrote that post, so RealCount can tell when a follower interacted with the creator.

RealCount runs parameterized Cypher queries and batches writes in transactions. Account IDs must be unique. A full-text index supports bio searches. Agents can query the same file through Relate's optional read-only MCP server. [Graph model and scoring rules](docs/follower-evidence.md)

## Setup and run

[Open the browser demo](https://real-count-7b858c60.base44.app) or [run its source locally](docs/judge-app.md). The browser rebuilds a fictional export with Relate WASM. The native `.rl` file remains the source.

Install Git and Python 3.11 or newer with pip and venv. You need internet access for the clone and package install. The synthetic demo then runs locally.

```sh
git clone https://github.com/gabchess/realcount.git
cd realcount
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[ui]"
.\.venv\Scripts\realcount.exe report
.\.venv\Scripts\realcount.exe ui
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[ui]'
.venv/bin/realcount report
.venv/bin/realcount ui
```

The report reads the bundled file. Look for `Denominator: 2000 current followers of Me`. With the last command running, open [the local dashboard](http://127.0.0.1:8501). Choose **Overview** to see the follower tiers. Press Ctrl+C in the terminal to stop the dashboard.

![Synthetic follower counts in the RealCount dashboard](docs/screenshots/overview.png)

[Follow one account from the largest group to its protection evidence](docs/demo-walkthrough.md)

## Where the data lives

The committed [synthetic store](data/realcount-demo.rl) holds the followers and their evidence at **November 28, 2026, 12:00 UTC**. Browsing the dashboard reads the store. Saving an approval or running a simulation writes to the selected file. Use an extra copy for those steps.

To inspect a changed copy or rebuild the demo, follow the [synthetic store guide](docs/synthetic-store.md). The [optional live CLI](docs/live-mode.md) keeps private owner files under `.realcount/data/live/` in the user's home directory. It requires separate authorization. Live X access and billing remain unverified. The synthetic demo cannot establish compliance with X policy.

### Licenses

RealCount uses the Apache License 2.0. The Python install brings in Relate DB 1.4.0 (Apache-2.0) and Typer (MIT). The dashboard uses Streamlit (Apache-2.0), and the test suite uses pytest (MIT). Installed packages carry their own license notices. [RealCount license](LICENSE) · [Dependency versions](pyproject.toml)

### AI use

Initial research used Perplexity Computer. OpenAI Codex helped write the application and its tests. Its contributions also include project documentation.

The demo runs locally without an AI service. In an optional Windows rehearsal, Codex CLI used a hosted model and the read-only Relate server to explain why `synthetic-0461` qualified for protection. [Read-only setup](docs/agent-access.md) · [Six recorded answers](docs/agent-example.md)
