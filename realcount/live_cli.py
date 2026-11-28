"""Operator commands for the optional owner-bound X adapter."""

from functools import wraps
import json
from typing import Annotated

import typer

from .live import ExecutionStopped, Live, Limits, estimate
from .x_api import LiveError

app = typer.Typer(no_args_is_help=True, help="Review your own X followers. Execution defaults to an offline preview.")
Owner = Annotated[str, typer.Option("--owner-id", help="Immutable numeric X user ID.")]
Target = Annotated[list[str], typer.Argument(help="Exact numeric target IDs.")]
Cap = Annotated[str, typer.Option("--cap-usd", help="Total lifetime dollar ceiling for this owner ledger.")]
Size = Annotated[int, typer.Option("--page-size", min=1, max=1000)]
Pages = Annotated[int, typer.Option("--max-pages", min=1, max=1000, help="Maximum pages per list traversal.")]


def output(fn):
    @wraps(fn)
    def command(*args, **kwargs):
        try:
            result = fn(*args, **kwargs)
        except LiveError as exc:
            if isinstance(exc, ExecutionStopped):
                typer.echo(json.dumps(exc.summary, indent=2, ensure_ascii=True))
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from None
        except Exception:
            # Provider and storage exceptions can contain private arguments.
            typer.echo("Live operation stopped. Inspect live status before retrying.", err=True)
            raise typer.Exit(1) from None
        typer.echo(json.dumps(result, indent=2, ensure_ascii=True))
    return command


def typed(phrase):
    typer.echo(f"Type exactly: {phrase}")
    return input()


@app.command("estimate")
@output
def cost(followers: int = 5000, page_size: Size = 100, max_pages: Pages = 50):
    """Estimate standard read costs without credentials or network access."""
    return estimate(followers, page_size, max_pages)


@app.command()
@output
def ingest(owner_id: Owner, cap_usd: Cap, page_size: Size, max_pages: Pages,
           restart: bool = False, resume: bool = False,
           allowlisted_id: list[str] | None = None, engaged_id: list[str] | None = None):
    """Bind the read grant, then stage follower, following and block-list pages."""
    return Live(owner_id).ingest(Limits(cap_usd, page_size, max_pages), restart=restart, resume=resume,
                                 allowlisted=allowlisted_id or [], engaged=engaged_id or [])


@app.command()
@output
def plan(owner_id: Owner, targets: Annotated[list[str] | None, typer.Argument()] = None,
         offset: int = 0, limit: int = 25):
    """Browse a local follower page or review exact IDs and their safeguards."""
    return Live(owner_id).plan(targets, offset=offset, limit=limit)


@app.command()
@output
def approve(owner_id: Owner, targets: Target, review_token: Annotated[str, typer.Option("--review-token")],
            clear_unknown: Annotated[list[str], typer.Option("--clear-unknown")]):
    """Approve only the reviewed IDs. Clear unknown engagement and allowlist facts per ID."""
    return Live(owner_id).approve(targets, review_token, clear_unknown)


@app.command()
@output
def execute(owner_id: Owner, confirm: bool = False, cap_usd: str | None = None,
            page_size: int | None = None, max_pages: int | None = None,
            block_usd: str | None = None, unblock_usd: str | None = None, resume: bool = False):
    """Preview locally. Confirmed execution needs explicit spend bounds and exact typed consent."""
    service = Live(owner_id)
    try:
        limits = Limits(cap_usd, page_size, max_pages, block_usd, unblock_usd) if confirm else None
    except LiveError as cause:
        raise ExecutionStopped(cause, service.owner) from None
    return service.execute(limits, confirm=confirm, prompt=typed, resume=resume)


@app.command()
@output
def status(owner_id: Owner):
    """Read local reservations, cooldown, snapshot and action history."""
    return Live(owner_id).status()


@app.command()
@output
def recover(target: str, owner_id: Owner, cap_usd: Cap, page_size: Size, max_pages: Pages,
            confirm: Annotated[bool, typer.Option("--confirm")] = False, unblock_usd: str | None = None):
    """Inspect one uncertain target. Confirmed cleanup can send a single outstanding unblock."""
    if not confirm:
        raise LiveError("Use live status for an offline inspection. Recovery needs --confirm.")
    return Live(owner_id).recover(target, Limits(cap_usd, page_size, max_pages, unblock_usd=unblock_usd),
                                  prompt=typed)
