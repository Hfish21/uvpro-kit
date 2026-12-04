"""aprs show|setup|on|off|path"""

from __future__ import annotations

import asyncio

import typer

from ...core import aprs as aprs_mod
from ...core import ops, snapshot, store
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    connected,
    emit_json,
    note,
    out,
    run_radio,
    write,
)

app = typer.Typer(help="Share your position with your group over APRS or BSS.",
                  no_args_is_help=True)


@app.command("show")
def show(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show how position sharing is set up right now.

    Example: uvpro aprs show
    """
    async def main():
        async with connected(radio) as rd:
            return await snapshot.capture(rd, note)

    data = aprs_mod.describe(asyncio.run(main()))
    if as_json:
        emit_json(data)
        return
    out.print(f"Sharing      {data['sharing']} ({data['format']})")
    out.print(f"Identity     {data['identity'] or '-'}  symbol {data['symbol'] or '-'}")
    out.print(f"Interval     {data['interval_s']} s")
    out.print(f"Message      {data['message'] or '-'}")
    out.print(f"Path         {data['path'] if data['path'] is not None else 'unknown'}")
    freq = data["active_frequency"]
    out.print(f"Beacons on   {data['beacon_channel']} channel: region {data['active_region']} "
              f"slot {data['active_slot']}" + (f" ({freq:.4f} MHz)" if freq else ""))


@app.command("setup")
def setup(
    mode: str = typer.Option(..., help="standard (144.390, reaches aprs.fi), private (your own "
                                       "simplex frequency, APRS) or bss (Benshi radios only)."),
    freq: float | None = typer.Option(None, "--freq", help="MHz; required for private and bss."),
    region: int | None = typer.Option(None, "--region", "-r", help="Region for the beacon channel "
                                                                   "(default: active)."),
    slot: int = typer.Option(30, help="Slot for the beacon channel."),
    interval: int = typer.Option(aprs_mod.DEFAULT_INTERVAL, help="Seconds between beacons "
                                                                  "(multiple of 10)."),
    message: str = typer.Option("", help="Beacon comment, up to 18 characters. {callsign} works."),
    path: str | None = typer.Option(None, help="Digipeater path (default: WIDE1-1,WIDE2-1 for "
                                               "standard, none otherwise)."),
    sharing: bool = typer.Option(
        True, "--sharing/--no-sharing",
        help="Start beaconing now, or only set it up for `uvpro aprs on`.",
    ),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Set the radio up to beacon your position. Puts the beacon channel in a slot, selects it,
    and fills in your callsign from `uvpro setup`.

    Example: uvpro aprs setup --mode standard --interval 300 --message "{callsign} trail"
    """
    identity = store.require_identity()
    build = ops.aprs_setup(identity, mode=mode, freq=freq, region=region, slot=slot,
                           interval=interval, message=message, path=path, enabled=sharing)
    write(radio, build,
          command=f"aprs setup --mode {mode}", label=f"aprs-{mode}", yes=yes, dry_run=dry_run,
          as_json=as_json)


def _toggle(on: bool, radio, yes, dry_run, as_json):
    build = ops.set_sharing(on)
    word = "on" if on else "off"
    write(radio, build, command=f"aprs {word}", label=f"aprs-{word}", yes=yes, dry_run=dry_run,
          as_json=as_json)


@app.command("on")
def on(radio: RadioOpt = None, yes: YesOpt = False, dry_run: DryRunOpt = False,
       as_json: JsonOpt = False) -> None:
    """Start beaconing position. Switches to the APRS channel (beacons go out on the selected
    channel), preferring the one in the region you're on.

    Example: uvpro aprs on
    """
    _toggle(True, radio, yes, dry_run, as_json)


@app.command("off")
def off(radio: RadioOpt = None, yes: YesOpt = False, dry_run: DryRunOpt = False,
        as_json: JsonOpt = False) -> None:
    """Stop beaconing position. Everything else stays set up.

    Example: uvpro aprs off --yes
    """
    _toggle(False, radio, yes, dry_run, as_json)


@app.command("path")
def path_cmd(
    new_path: str | None = typer.Argument(None, help="New path, e.g. WIDE1-1,WIDE2-1. Use \"\" "
                                                     "for none. Omit to show the current one."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Show or set the APRS digipeater path.

    Example: uvpro aprs path WIDE1-1,WIDE2-1
    """
    if new_path is None:
        now = run_radio(radio, lambda rd: rd.aprs_path())
        if as_json:
            emit_json({"path": now})
        else:
            out.print(f"APRS path: {now or '(none)'}")
        return

    build = ops.set_aprs_path(new_path)
    write(radio, build, command=f"aprs path {new_path}", label="aprs-path", yes=yes,
          dry_run=dry_run, as_json=as_json)
