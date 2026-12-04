"""backup create|list|show|restore, and log."""

from __future__ import annotations

import asyncio

import typer

from ...core import snapshot, store
from ...core.channels import to_spec
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    connected,
    emit_json,
    note,
    out,
    table,
    write,
)

app = typer.Typer(help="Save, list and restore complete copies of the radio's setup.",
                  no_args_is_help=True)


def register(root: typer.Typer) -> None:
    root.add_typer(app, name="backup")
    root.command("log")(log_cmd)


@app.command("create")
def create(
    label: str = typer.Option("manual", "--label", "-l", help="A word to recognise it by."),
    radio: RadioOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Save everything on the radio: all regions, channels, settings and APRS setup.

    Example: uvpro backup create --label before-trip
    """
    async def main():
        async with connected(radio) as r:
            return await snapshot.capture(r, note)

    snap = asyncio.run(main())
    backup_id = snapshot.save(snap, label)
    path = snapshot.path_of(backup_id)
    if as_json:
        emit_json({"id": backup_id, "path": str(path)})
    else:
        out.print(f"[green]Backup saved:[/green] {backup_id}\n[dim]{path}[/dim]")


@app.command("list")
def list_cmd(as_json: JsonOpt = False) -> None:
    """List saved backups, oldest first.

    Example: uvpro backup list
    """
    items = snapshot.list_backups()
    if as_json:
        emit_json(items)
        return
    if not items:
        out.print("No backups yet. Make one with: uvpro backup create")
        return
    out.print(table(None, ["Id", "Taken", "Label", "Channels"],
                    [[b["id"], b["taken_at"][:19].replace("T", " "), b["label"], b["channels"]]
                     for b in items]))


@app.command("show")
def show(backup_id: str = typer.Argument(..., help="Backup id from `uvpro backup list`."),
         as_json: JsonOpt = False) -> None:
    """Show what a backup contains, region by region.

    Example: uvpro backup show 20261203-204741-before-trip
    """
    snap = snapshot.load(backup_id)
    if as_json:
        emit_json(snap.model_dump(mode="json"))
        return
    out.print(f"[bold]{backup_id}[/bold] taken {snap.taken_at}, active region "
              f"{snap.active_region + 1}")
    for r, slots in enumerate(snap.regions):
        used = [(s, to_spec(d)) for s, d in enumerate(slots) if to_spec(d)]
        name = snap.region_names[r] if r < len(snap.region_names) else ""
        out.print(f"Region {r + 1} {name!r}: {len(used)} channel(s)")
        for s, spec in used:
            out.print(f"  {s + 1:>2}  {spec.name:<10}  {spec.rx:.4f}")


@app.command("restore")
def restore(
    backup_id: str = typer.Argument(..., help="Backup id from `uvpro backup list`."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Put the radio back exactly as a backup recorded it. Shows the changes first.

    Example: uvpro backup restore 20261203-204741-before-trip --dry-run
    """
    target = snapshot.load(backup_id)

    def build(current):
        desired = target.copy_deep()
        if desired.aprs_path is None:
            desired.aprs_path = current.aprs_path
        if desired.buttons is None:
            desired.buttons = current.buttons
        return desired

    write(radio, build, command=f"backup restore {backup_id}", label="restore", yes=yes,
          dry_run=dry_run, as_json=as_json)


def log_cmd(limit: int = typer.Option(20, "--limit", "-n", help="How many recent entries."),
            as_json: JsonOpt = False) -> None:
    """Show recent writes to the radio and the backup taken before each.

    Example: uvpro log -n 5
    """
    entries = store.read_log(limit)
    if as_json:
        emit_json(entries)
        return
    if not entries:
        out.print("Nothing written yet.")
        return
    for e in entries:
        colour = "green" if e["result"] == "ok" else "yellow"
        out.print(f"[bold]{e['at'][:19].replace('T', ' ')}[/bold]  {e['command']}  "
                  f"[{colour}]{e['result']}[/{colour}]  {e['changes']} change(s)"
                  + (f"  backup {e['backup']}" if e.get("backup") else ""))
        for line in e["summary"][:10]:
            out.print(f"    {line}")
        if len(e["summary"]) > 10:
            out.print(f"    ... and {len(e['summary']) - 10} more")
