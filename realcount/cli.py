"""Commands for the offline synthetic graph slice."""

import json
from pathlib import Path
from time import perf_counter
from typing import Annotated

import typer

from . import graph
from .live_cli import app as live_app
from .demo_data import DEFAULT_SEED
from .graph import (DEFAULT_DATABASE, DemoStoreError, bios_store, build_demo, cluster_store, inspect_store,
                    protect_store, explain_account, read_report_inputs, score_store, search_bios, SEARCH_LIMIT)
from .explain import render_explanation
from .report import build_report, render_text
from .values import json_value

app = typer.Typer(no_args_is_help=True, help="Build, score and inspect a synthetic follower graph.")
app.add_typer(live_app, name="live")


@app.command()
def demo(
    database: Annotated[Path, typer.Option("--database", "-d", help="Synthetic .rl destination.")] = DEFAULT_DATABASE,
    seed: Annotated[int, typer.Option(min=0, max=2**63 - 1)] = DEFAULT_SEED,
    rebuild: Annotated[bool, typer.Option(help="Replace only an identified synthetic demo.")] = False,
) -> None:
    """Create or reuse 2,000 synthetic followers and analyze their scores and groups."""
    started = perf_counter()
    try:
        result = build_demo(database, seed=seed, rebuild=rebuild)
        bio_analysis = bios_store(database)
        clusters = cluster_store(database)
        protection = protect_store(database)
        analysis = score_store(database)
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps({"action": result.action, "database": str(result.path),
                          "followers": result.followers, "seed": result.seed,
                          "logical_digest": result.digest,
                          "analysis": analysis, "clusters": clusters, "protection": protection, "bios": bio_analysis,
                          "elapsed_seconds": round(perf_counter() - started, 3)}, indent=2))


@app.command("inspect")
def inspect_command(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
) -> None:
    """Print fixture counts and graph relationships from a read-only connection."""
    try:
        typer.echo(json.dumps(json_value(inspect_store(database)), indent=2, sort_keys=True))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def score(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
) -> None:
    """Score current followers after refreshing protection and groups."""
    started = perf_counter()
    try:
        result = score_store(database)
        typer.echo(json.dumps({**result, "elapsed_seconds": round(perf_counter() - started, 3)}, indent=2))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def bios(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
) -> None:
    """Compare current follower bios and refresh their evidence."""
    try:
        typer.echo(json.dumps(bios_store(database), indent=2))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command("search-bios")
def search_bios_command(
    query: Annotated[str, typer.Argument(help="Full-text query against observed follower bios.")],
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    limit: Annotated[int, typer.Option(min=1, max=SEARCH_LIMIT)] = 10,
    json_output: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Find current followers whose bios match a full-text query."""
    try:
        result = search_bios(database, query, limit)
        if json_output:
            typer.echo(json.dumps(json_value(result), indent=2))
        else:
            typer.echo(f"{len(result['results'])} matching follower(s) shown.")
            for row in result["results"]:
                typer.echo(f"{row['id']} ({row['score']:.3f}): {row['bio']}")
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def cluster(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
) -> None:
    """Find look-alike groups using shared graph neighbors."""
    try:
        typer.echo(json.dumps(cluster_store(database), indent=2))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def protect(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    json_output: Annotated[bool, typer.Option("--json/--text", help="Choose JSON or a short summary.")] = True,
) -> None:
    """Record protection from badge observations and graph paths."""
    try:
        result = protect_store(database)
        if json_output:
            typer.echo(json.dumps(result, indent=2))
        else:
            typer.echo(f"Computed rules cover {result['account_count']} follower(s) with "
                       f"{result['reason_count']} protection reason(s) as of {result['as_of']}.")
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def explain(
    identity: Annotated[str, typer.Argument(help="Current follower's @username or exact account id.")],
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    json_output: Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")] = False,
) -> None:
    """Show why a follower received its tier, including missing observations."""
    try:
        result = explain_account(database, identity)
        typer.echo(json.dumps(json_value(result), indent=2, sort_keys=True) if json_output else render_explanation(result))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def ui(
    database: Annotated[str, typer.Option("--database", "-d", help="Literal path to a synthetic .rl store.")] = str(DEFAULT_DATABASE),
    port: Annotated[int, typer.Option(min=1024, max=65535, help="Local dashboard port.")] = 8501,
) -> None:
    """Open the local audit and simulation dashboard at 127.0.0.1."""
    from .dashboard import launch

    try:
        launch(database, port)
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def report(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    json_output: Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")] = False,
) -> None:
    """Read verified persisted analysis; refuse stale or incomplete scores."""
    try:
        result = build_report(*read_report_inputs(database))
        typer.echo(json.dumps(json_value(result), indent=2, sort_keys=True) if json_output else render_text(result))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def plan(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    maximum: Annotated[int, typer.Option("--max", min=1, help="Maximum followers on this review page.")] = 25,
    offset: Annotated[int, typer.Option(min=0, help="Skip followers from preceding review pages.")] = 0,
) -> None:
    """Read an unchecked review page. Planning grants no approval."""
    _review_result(graph.plan_review, database, maximum, offset)


def _review_result(operation, *args):
    try:
        typer.echo(json.dumps(json_value(operation(*args)), indent=2))
    except (DemoStoreError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def approve(
    account_ids: Annotated[list[str], typer.Argument(help="Exact IDs selected on one review page.")],
    review_token: Annotated[str, typer.Option("--review-token", help="Token from that plan page.")],
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
) -> None:
    """Approve selected followers for local simulation only."""
    _review_result(graph.approve_review, database, account_ids, review_token)


@app.command()
def execute(
    database: Annotated[Path, typer.Option("--database", "-d")] = DEFAULT_DATABASE,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Simulate the approved queue (default).")] = True,
    confirm: Annotated[bool, typer.Option("--confirm", help="Live execution is unavailable.")] = False,
    live: Annotated[bool, typer.Option("--live", help="Live execution is unavailable.")] = False,
) -> None:
    """Run approved simulations and report zero real removals."""
    if confirm or live or not dry_run:
        typer.echo("Live execution is unavailable. Run realcount execute --dry-run.", err=True)
        raise typer.Exit(1)
    _review_result(graph.execute_review, database)


if __name__ == "__main__":
    app()
