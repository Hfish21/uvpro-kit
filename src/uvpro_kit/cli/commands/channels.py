"""channels list|set|clear|import|export"""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from ...core import chirp
from ...core.channels import ChannelSpec, blank, from_spec, to_spec
from ...core.errors import UserError
from ...core.radio import Radio
from ...core.tones import (
    BANDWIDTHS,
    MODES,
    POWERS,
    format_offset,
    format_tone,
    parse_choice,
    parse_mhz,
    parse_tone,
)
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    emit_json,
    note,
    out,
    region_arg,
    run_radio,
    slot_arg,
    table,
    write,
)

app = typer.Typer(help="View and edit channels, and import/export CHIRP CSV files.",
                  no_args_is_help=True)

RegionOpt = typer.Option(None, "--region", "-r", help="Region 1-6 (default: the active one).")


async def _read_region(radio: Radio, region: int | None) -> tuple[int, list[dict]]:
    start = await radio.active_region()
    r = region_arg(region, start)
    async with radio.in_region(r):
        dumps = [c.model_dump(mode="json") for c in await radio.channels()]
    return r, dumps


def _rows(dumps: list[dict], include_empty: bool) -> list[dict]:
    rows = []
    for s, d in enumerate(dumps):
        spec = to_spec(d)
        if spec is None:
            if include_empty:
                rows.append({"slot": s + 1, "empty": True})
            continue
        rows.append({"slot": s + 1, **spec.view(), "offset": format_offset(spec.rx, spec.tx)})
    return rows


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
    r, dumps = run_radio(radio, lambda rd: _read_region(rd, region))
    rows = _rows(dumps, show_all)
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
    s = slot_arg(slot)
    if tx is not None and offset is not None:
        raise UserError("Give --tx or --offset, not both.")

    def build(current):
        r = region_arg(region, current.active_region)
        existing = to_spec(current.regions[r][s])
        if existing is None and rx is None:
            raise UserError(f"Slot {slot} is empty; give at least --rx to create a channel.")
        spec = existing or ChannelSpec(name="", rx=0.0, tx=0.0)
        new_rx = parse_mhz(rx) if rx is not None else spec.rx
        if tx is not None:
            new_tx = parse_mhz(tx)
        elif offset is not None:
            new_tx = round(new_rx + offset, 6)
        elif existing is not None:
            new_tx = round(new_rx + (spec.tx - spec.rx), 6)  # keep the existing offset
        else:
            new_tx = new_rx
        updated = ChannelSpec(
            name=name if name is not None else spec.name,
            rx=new_rx,
            tx=new_tx,
            tx_tone=parse_tone(tone) if tone is not None else spec.tx_tone,
            rx_tone=parse_tone(rx_tone) if rx_tone is not None else spec.rx_tone,
            power=parse_choice(power, POWERS, "power") if power else spec.power,
            bandwidth=parse_choice(bandwidth, BANDWIDTHS, "bandwidth") if bandwidth
            else spec.bandwidth,
            mode=parse_choice(mode, MODES, "mode") if mode else spec.mode,
            scan=scan if scan is not None else spec.scan,
            tx_disable=spec.tx_disable,
        )
        current.regions[r][s] = from_spec(updated, s, current.regions[r][s])
        return current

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
    s = slot_arg(slot)

    def build(current):
        r = region_arg(region, current.active_region)
        current.regions[r][s] = blank(s)
        return current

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

    def build(current):
        r = region_arg(region, current.active_region)
        slots = [blank(i) for i in range(30)]
        for i, spec in enumerate(result.channels):
            slots[i] = from_spec(spec, i, current.regions[r][i])
        current.regions[r] = slots
        return current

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
    r, dumps = run_radio(radio, lambda rd: _read_region(rd, region))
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
