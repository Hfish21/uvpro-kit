"""Shared CLI plumbing: options, output, running radio sessions, the write flow."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, is_dataclass
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

from ..core import store
from ..core.changes import Change, SessionResult, write_session
from ..core.errors import UserError
from ..core.radio import Radio
from ..core.snapshot import Snapshot
from ..core.transport import Link

out = Console()
err = Console(stderr=True)

JsonOpt = Annotated[bool, typer.Option("--json", help="Print machine-readable JSON.")]
RadioOpt = Annotated[
    str | None,
    typer.Option("--radio", envvar="UVPRO_RADIO", help="Radio Bluetooth id (default: from setup)."),
]
YesOpt = Annotated[bool, typer.Option("--yes", "-y", help="Write without asking to confirm.")]
DryRunOpt = Annotated[
    bool, typer.Option("--dry-run", help="Show what would change; write nothing.")
]


def _jsonable(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    return str(obj)


def emit_json(data: Any) -> None:
    print(json.dumps(data, default=_jsonable, indent=2))


def note(message: str, as_json: bool = False) -> None:
    """Progress and info lines. Always stderr, so --json stdout stays clean."""
    err.print(f"[dim]{message}[/dim]")


def table(title: str | None, columns: list[str], rows: list[list[Any]]) -> Table:
    t = Table(title=title, title_justify="left", show_lines=False)
    for c in columns:
        t.add_column(c)
    for r in rows:
        t.add_row(*["" if v is None else str(v) for v in r])
    return t


@asynccontextmanager
async def connected(radio_opt: str | None, quiet: bool = False):
    radio_id = store.require_radio_id(radio_opt)
    if not quiet:
        note("Connecting to the radio...")
    async with Link(radio_id) as link:
        yield Radio(link)


def run_radio(radio_opt: str | None, fn: Callable[[Radio], Awaitable[Any]]) -> Any:
    async def main():
        async with connected(radio_opt) as radio:
            return await fn(radio)

    return asyncio.run(main())


def _confirm_factory(yes: bool, as_json: bool) -> Callable[[list[Change]], bool]:
    def confirm(changes: list[Change]) -> bool:
        if not as_json:
            out.print(f"\n[bold]{len(changes)} change(s) to write:[/bold]")
            for c in changes:
                out.print(f"  {c.describe()}")
        if yes:
            return True
        if as_json:
            raise UserError("Add --yes (or --dry-run) when using --json; there's no prompt.")
        return typer.confirm("\nWrite these to the radio?", default=False)

    return confirm


def write(
    radio_opt: str | None,
    build: Callable[[Snapshot], Snapshot],
    *,
    command: str,
    label: str,
    yes: bool,
    dry_run: bool,
    as_json: bool,
    prepare: Callable[[Radio], Awaitable[Callable[[Snapshot], Snapshot]]] | None = None,
) -> SessionResult:
    """Run one change-engine write and report the result."""

    async def main():
        async with connected(radio_opt) as radio:
            b = await prepare(radio) if prepare else build
            return await write_session(
                radio, b, command=command, label=label,
                confirm=_confirm_factory(yes, as_json), dry_run=dry_run,
                progress=lambda m: note(m),
            )

    note("Reading the whole radio first (about 30 seconds)...")
    result = asyncio.run(main())
    report(result, as_json)
    if result.cancelled:
        raise typer.Exit(1)
    return result


def report(result: SessionResult, as_json: bool) -> None:
    if as_json:
        emit_json(result.to_dict())
        return
    if not result.changes:
        out.print("No changes. The radio already matches.")
    elif result.dry_run:
        out.print(f"[bold]Dry run: {len(result.changes)} change(s) would be written:[/bold]")
        for c in result.changes:
            out.print(f"  {c.describe()}")
    elif result.cancelled:
        out.print("Cancelled. Nothing was written.")
    else:
        out.print(f"[green]Wrote {len(result.written)} change(s).[/green] "
                  f"Backup taken first: [bold]{result.backup}[/bold]")
        for p in result.problems:
            out.print(f"[yellow]Warning:[/yellow] {p}")


def region_arg(region: int | None, default: int) -> int:
    """User regions are 1-6; returns 0-based."""
    if region is None:
        return default
    if not 1 <= region <= 6:
        raise UserError(f"Region must be 1-6, not {region}.")
    return region - 1


def slot_arg(slot: int) -> int:
    if not 1 <= slot <= 30:
        raise UserError(f"Slot must be 1-30, not {slot}.")
    return slot - 1
