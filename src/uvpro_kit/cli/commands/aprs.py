"""aprs show|setup|on|off|path"""

from __future__ import annotations

import asyncio

import typer

from ...core import aprs as aprs_mod
from ...core import snapshot, store
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    connected,
    emit_json,
    note,
    out,
    region_arg,
    run_radio,
    slot_arg,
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
    plan = aprs_mod.AprsPlan(
        mode=mode, frequency=freq, region=None if region is None else region_arg(region, 0),
        slot=slot_arg(slot), interval=interval, message=message, path=path,
    )
    write(radio, lambda cur: aprs_mod.apply_plan(cur, plan, identity),
          command=f"aprs setup --mode {mode}", label=f"aprs-{mode}", yes=yes, dry_run=dry_run,
          as_json=as_json)


def _toggle(on: bool, radio, yes, dry_run, as_json):
    def build(cur):
        cur.beacon["should_share_location"] = on
        return cur

    word = "on" if on else "off"
    write(radio, build, command=f"aprs {word}", label=f"aprs-{word}", yes=yes, dry_run=dry_run,
          as_json=as_json)


@app.command("on")
def on(radio: RadioOpt = None, yes: YesOpt = False, dry_run: DryRunOpt = False,
       as_json: JsonOpt = False) -> None:
    """Start beaconing position (uses the setup from `uvpro aprs setup`).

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

    def build(current):
        current.aprs_path = new_path
        return current

    write(radio, build, command=f"aprs path {new_path}", label="aprs-path", yes=yes,
          dry_run=dry_run, as_json=as_json)
