"""channels list|set|clear|import|export"""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from ...core import chirp, ops
from ...core.channels import to_spec
from ...core.errors import UserError
from ...core.tones import (
    format_tone,
)
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    emit_json,
    note,
    out,
    run_radio,
    table,
    write,
)

app = typer.Typer(help="View and edit channels, and import/export CHIRP CSV files.",
                  no_args_is_help=True)

RegionOpt = typer.Option(None, "--region", "-r", help="Region 1-6 (default: the active one).")


@app.command("list")
def list_cmd(
    region: int | None = RegionOpt,
    show_all: bool = typer.Option(False, "--all", help="Include empty slots."),
    radio: RadioOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show the channels in a region.

    Example: uvpro channels list --region 2
    """
    r, dumps = run_radio(radio, lambda rd: ops.read_region(rd, region))
    rows = ops.channel_rows(dumps, show_all)
    if as_json:
        emit_json({"region": r + 1, "channels": rows})
        return
    body = []
    for row in rows:
        if row.get("empty"):
            body.append([row["slot"], "-", "", "", "", "", "", "", ""])
            continue
        body.append([row["slot"], row["name"], f"{row['rx']:.4f}", row["offset"],
                     "" if row["tx_tone"] == "none" else row["tx_tone"],
                     "" if row["rx_tone"] == "none" else row["rx_tone"],
                     row["power"], row["bandwidth"], "yes" if row["scan"] else ""])
    out.print(table(f"Region {r + 1}", ["Slot", "Name", "RX MHz", "Offset", "Tone", "RX tone",
                                        "Power", "Width", "Scan"], body))


@app.command("set")
def set_cmd(
    slot: int = typer.Argument(..., help="Slot 1-30."),
    region: int | None = RegionOpt,
    name: str | None = typer.Option(None, help="Up to 10 characters."),
    rx: float | None = typer.Option(None, help="Receive frequency in MHz."),
    tx: float | None = typer.Option(None, help="Transmit frequency in MHz (instead of --offset)."),
    offset: float | None = typer.Option(None, help="Repeater offset in MHz, e.g. -0.6 or +5."),
    tone: str | None = typer.Option(None, "--tone", "--tx-tone",
                                    help="Transmit tone: 100.0, D023 or none."),
    rx_tone: str | None = typer.Option(None, help="Receive tone: 100.0, D023 or none."),
    power: str | None = typer.Option(None, help="high, medium or low."),
    bandwidth: str | None = typer.Option(None, help="wide or narrow."),
    mode: str | None = typer.Option(None, help="fm or am."),
    scan: bool | None = typer.Option(None, "--scan/--no-scan", help="Include in scanning."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Create or edit one channel. Options you leave out keep their current value.

    Example: uvpro channels set 3 --name "MOAB RPT" --rx 146.76 --offset -0.6 --tone 100
    """
    build = ops.set_channel(slot, region, name=name, rx=rx, tx=tx, offset=offset, tone=tone,
                            rx_tone=rx_tone, power=power, bandwidth=bandwidth, mode=mode, scan=scan)
    write(radio, build, command=f"channels set {slot}", label=f"set-slot-{slot}", yes=yes,
          dry_run=dry_run, as_json=as_json)


@app.command("clear")
def clear(
    slot: int = typer.Argument(..., help="Slot 1-30."),
    region: int | None = RegionOpt,
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Empty one channel slot.

    Example: uvpro channels clear 12 --region 2
    """
    build = ops.clear_channel(slot, region)
    write(radio, build, command=f"channels clear {slot}", label=f"clear-slot-{slot}", yes=yes,
          dry_run=dry_run, as_json=as_json)


@app.command("import")
def import_cmd(
    file: Path = typer.Argument(..., help="A CSV file exported from CHIRP."),
    region: int | None = RegionOpt,
    truncate_names: bool = typer.Option(False, help="Cut names longer than 10 characters."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Load a CHIRP CSV into a region, replacing what's there. Rows that don't fit are listed.

    Example: uvpro channels import repeaters.csv --region 3 --dry-run
    """
    if not file.exists():
        raise UserError(f"No such file: {file}")
    result = chirp.import_csv(file.read_text(), truncate_names=truncate_names)
    for sk in result.skipped:
        note(f"Skipping row {sk.row} ({sk.name or 'no name'}): {sk.reason}")
    if not result.channels:
        raise UserError("No usable channels in that file.")

    build = ops.replace_region(result.channels, region)
    write(radio, build, command=f"channels import {file.name}", label="import", yes=yes,
          dry_run=dry_run, as_json=as_json)


@app.command("export")
def export(
    region: int | None = RegionOpt,
    output: Path | None = typer.Option(
        None, "--output", "-o", help="File to write (default: print)."
    ),
    radio: RadioOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Write a region as a CHIRP CSV file that CHIRP can open.

    Example: uvpro channels export --region 1 -o home.csv
    """
    r, dumps = run_radio(radio, lambda rd: ops.read_region(rd, region))
    text = chirp.export_csv([to_spec(d) for d in dumps])
    if output:
        output.write_text(text)
    if as_json:
        emit_json({"region": r + 1, "file": str(output) if output else None, "csv": text})
    elif output:
        out.print(f"Wrote region {r + 1} to {output}")
    else:
        sys.stdout.write(text)


__all__ = ["app", "format_tone"]
