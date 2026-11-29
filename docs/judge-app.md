# Judge app graph

## Run the app locally

Use Node.js 24 or later. From the repository root:

```shell
cd judge-app
npm ci
npm test
npm run lint
npm run build
npm run dev -- --host 127.0.0.1 --port 5182 --strictPort
```

Open `http://127.0.0.1:5182`. No Base44 account, credentials or environment file is required. The Base44 plugin warns that its backend is unconfigured locally. The graph and practice flow use browser memory and need no backend.

The source keeps the Base44 TanStack Start framework, managed error capture and auth scaffold. The repository exports only the files used by this app. Vite generates `src/routeTree.gen.ts` during dev and build.

The tests reconstruct the full fixture with Relate WASM and check the saved analysis, live interaction receipts, explicit approval, protection at action boundaries, unchanged follow relationships and isolated practice state. CI runs the same install, test, lint and build commands.

The browser app loads the exported [`graph-fixture.json`](../judge-app/public/graph-fixture.json). The fictional native graph in [`data/realcount-demo.rl`](../data/realcount-demo.rl) is the source of record. Its SHA256 is `50eb8d7f8b9ef25f69b2f1e48870275188b3e3d246a4d3fd75615ba0725f3695`.

## Regenerate the browser fixture

Complete the Python setup in the [README](../README.md). Run these commands from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts/export_judge_graph.py data/realcount-demo.rl judge-app/public/graph-fixture.json
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_judge_export.py
Get-FileHash data/realcount-demo.rl -Algorithm SHA256
Get-FileHash judge-app/public/graph-fixture.json -Algorithm SHA256
```

The exporter reads a temporary copy of the native file. It writes 6,286 nodes and 14,502 relationships, including their properties and endpoint IDs. The JSON also records the native version and property types, so the browser can restore floats such as `1.0`.

The fixture is 5,321,674 bytes. Its SHA256 is `935e1d951474fdb2b414510160819b9a3c569f3f43a2303ef44703528a4c6ffc`. Repeated exports with Relate 1.4.0 preserve those bytes. Stop if either hash differs when reproducing this demo.

Both paths are required. The output directory must exist. The exporter rejects using the input file as its output, including a hard link. Every graph record must carry `synthetic:true`. The fixture contains graph data only; query answers and local paths stay outside it.

## Browser behavior

The app uses `@relate/relate-wasm` 1.4.0 in a Web Worker. This WASM package cannot open the native `.rl` file directly. It rebuilds the exported graph in memory and runs Cypher against it. Native node IDs can change during import, so the worker maps source IDs to imported nodes.

Scores and groups come from the saved native analysis. Browser queries read that evidence. The browser does not rerun the native analysis pipeline.

Each visitor has separate worker memory. Refreshing or resetting the demo starts a fresh session. Practice approval stays in that session and leaves the graph unchanged.

`Account.protected` means the profile is private. Review protection uses the saved `tier` and `PROTECTED_BY` relationships. Engagement receipts use stable post IDs and UTC timestamps.
