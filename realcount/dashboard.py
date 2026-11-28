"""Load verified dashboard data and supervise the optional local UI process."""

from dataclasses import dataclass
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from . import graph
from .report import build_report
from .rings import Analysis
from .signals import ScoredAccount


@dataclass(frozen=True)
class Audit:
    accounts: tuple[ScoredAccount, ...]
    report: dict
    clusters: Analysis | None
    provenance: dict
    explanation: dict | None


def read_audit(path: Path, account_id: str | None = None) -> Audit:
    """Reject composed reads when the file changed between readers."""
    if not path.is_file():
        raise graph.DemoStoreError(
            f"Database does not exist: {path}. Run realcount demo. {graph.REUSE_DATABASE}")
    before = hashlib.sha256(path.read_bytes()).digest()
    accounts, metadata, clusters = graph.read_report_inputs(path)
    provenance = graph.inspect_store(path)["metadata"]
    current = {a.observation.id for a in accounts}
    explanation = graph.explain_account(path, account_id, exact_id=True) if account_id in current else None
    if hashlib.sha256(path.read_bytes()).digest() != before:
        raise graph.DemoStoreError("The store changed while reading. Close other writers and reload the store.")
    return Audit(accounts, build_report(accounts, metadata, clusters), clusters, provenance, explanation)


def pair_dot(identity: str, pair: dict) -> str:
    """Draw one verified pair with quoted labels and fixed node identifiers."""
    quote = lambda value: json.dumps(str(value), ensure_ascii=False)
    lines = ["digraph {", 'graph [rankdir=LR, bgcolor="#FFFFFF"];',
             'node [shape=box, style="rounded,filled", fillcolor="#F4F6F8", color="#64748B", '
             'fontcolor="#17212B", fontname="sans-serif"];',
             'edge [color="#64748B", fontcolor="#17212B", fontname="sans-serif"];',
             f"a [label={quote(identity)}];", f"b [label={quote(pair['peer'])}];"]
    for i, feature in enumerate(pair["shared"]):
        label = f"{feature['label']}.{feature['key']}\n{feature['value']}"
        lines.extend([f"f{i} [label={quote(label)}];",
                      f"a -> f{i} [label={quote(feature['relation'])}];",
                      f"b -> f{i} [label={quote(feature['relation'])}];"])
    return "\n".join([*lines, "}"])


def launch(database: str, port: int) -> None:
    if not 1024 <= port <= 65535:
        raise graph.DemoStoreError("Choose a local port from 1024 to 65535.")
    path = Path(database).resolve()
    try:
        read_audit(path)
    except (graph.DemoStoreError, OSError):
        raise
    except Exception as exc:
        raise graph.DemoStoreError(
            "The audit could not be read. Check the file and choose a supported synthetic .rl store. "
            "Run realcount ui with your original --database argument after restoring the store.") from exc
    if find_spec("streamlit") is None:
        raise graph.DemoStoreError('Dashboard dependencies are missing. Run python -m pip install -e ".[ui]" from the repository.')
    payload = json.dumps({"database": str(path), "original_database": database})
    command = [sys.executable, "-m", "streamlit", "run", str(Path(__file__).with_name("ui_app.py")),
               "--server.address=127.0.0.1", f"--server.port={port}", "--server.headless=true",
               "--browser.gatherUsageStats=false", "--server.fileWatcherType=none",
               "--theme.base=light", "--theme.primaryColor=#1D4ED8", "--theme.backgroundColor=#FFFFFF",
               "--theme.secondaryBackgroundColor=#F4F6F8", "--theme.textColor=#17212B",
               "--", payload]
    child = subprocess.Popen(command, env={**os.environ, "DO_NOT_TRACK": "1"})
    print(f"Dashboard: http://127.0.0.1:{port}. Process {child.pid}. Press Ctrl+C to stop.", flush=True)

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    handled = (signal.SIGINT, signal.SIGTERM)
    if hasattr(signal, "SIGBREAK"):
        handled += (signal.SIGBREAK,)
    previous = {sig: signal.signal(sig, interrupted) for sig in handled}
    try:
        code = child.wait()
        if code:
            raise graph.DemoStoreError(f"Dashboard exited with status {code}. Check the port and server output.")
    except KeyboardInterrupt:
        pass
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
