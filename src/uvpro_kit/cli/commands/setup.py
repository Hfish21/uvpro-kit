"""setup, identity, scan, pair."""

from __future__ import annotations

import asyncio

import typer

from ...core import store
from ...core.errors import RadioError, UserError
from ...core.radio import Radio
from ...core.transport import Link, scan
from ..common import JsonOpt, RadioOpt, emit_json, note, out, table

identity_app = typer.Typer(help="Your callsign, SSID and APRS symbol (stored only on this Mac).",
                           no_args_is_help=True)


def register(app: typer.Typer) -> None:
    app.command("setup")(setup_cmd)
    app.command("scan")(scan_cmd)
    app.command("pair")(pair_cmd)
    app.add_typer(identity_app, name="identity")


def _find(timeout: float = 15.0):
    note("Looking for UV-PRO radios nearby...")
    return asyncio.run(scan(timeout))


def scan_cmd(as_json: JsonOpt = False) -> None:
    """List UV-PRO radios Bluetooth can see right now.

    Example: uvpro scan
    """
    radios = _find()
    if as_json:
        emit_json([r.__dict__ for r in radios])
        return
    if not radios:
        out.print("No UV-PRO found. Is it switched on and within a few metres?")
        return
    out.print(table(None, ["Id", "Name", "Signal (dBm)"], [[r.id, r.name, r.rssi] for r in radios]))


async def _test_read(radio_id: str):
    async with Link(radio_id) as link:
        return await Radio(link).device_info()


def pair_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Check pairing with the radio and walk through fixing it.

    macOS needs two steps: pair once in System Settings, then the radio has to be in
    pairing mode the first time this tool sends it a command.

    Example: uvpro pair
    """
    cfg = store.load_config()
    radio_id = radio or (cfg.radio.id if cfg.radio else None)
    if radio_id is None:
        found = _find()
        if not found:
            raise RadioError("No UV-PRO found.", "Switch it on, keep it close, and try again.")
        radio_id = found[0].id
    for attempt in range(3):
        try:
            info = asyncio.run(_test_read(radio_id))
        except RadioError as e:
            if as_json or attempt == 2:
                raise
            out.print(f"\n[yellow]{e.message}[/yellow]")
            if "pairing step" in e.message:
                out.print("Put the radio in [bold]pairing mode[/bold] now (see its manual).")
            elif "dropped" in e.message:
                out.print("Step 1: put the radio in [bold]pairing mode[/bold].\n"
                          "Step 2: open System Settings > Bluetooth, find UV-PRO under Nearby "
                          "Devices, and click Connect.\n"
                          "Step 3: put the radio in pairing mode once more.")
            else:
                out.print(e.hint or "")
            typer.confirm("Press Enter when ready", default=True, show_default=False)
            continue
        if cfg.radio is None or cfg.radio.id != radio_id:
            cfg.radio = store.RadioRef(id=radio_id)
            store.save_config(cfg)
        if as_json:
            emit_json({"paired": True, "radio": radio_id, "device_info": info})
        else:
            out.print(f"[green]Paired and talking.[/green] Radio {radio_id}, "
                      f"firmware {info.firmware_version}, {info.region_count} regions × "
                      f"{info.channel_count} channels.")
        return


def setup_cmd() -> None:
    """First-time setup: your callsign, choosing your radio, and pairing.

    Example: uvpro setup
    """
    cfg = store.load_config()
    current = cfg.identity
    out.print("[bold]Your identity[/bold] (used for APRS; never put into shared files)")
    while True:
        callsign = typer.prompt("Callsign", default=current.callsign if current else None)
        ssid = typer.prompt("APRS SSID (7 is usual for a handheld)",
                            default=current.ssid if current else 7, type=int)
        symbol = typer.prompt("APRS symbol (/[ walker, /> car, /j jeep)",
                              default=current.symbol if current else "/[")
        try:
            cfg.identity = store.Identity(callsign=callsign, ssid=ssid, symbol=symbol)
            break
        except ValueError as e:
            out.print(f"[red]{e}[/red]")
    store.save_config(cfg)
    out.print(f"Saved {cfg.identity.full}.\n")

    radios = _find()
    if not radios:
        raise RadioError("No UV-PRO found.",
                         "Switch it on, keep it close, then run `uvpro setup` again.")
    choice = radios[0]
    if len(radios) > 1:
        out.print(table(None, ["#", "Id", "Signal"],
                        [[i + 1, r.id, r.rssi] for i, r in enumerate(radios)]))
        pick = typer.prompt("Which radio is yours", default=1, type=int)
        choice = radios[pick - 1]
    cfg.radio = store.RadioRef(id=choice.id, name=choice.name)
    store.save_config(cfg)
    out.print(f"Using radio {choice.id}.\n")
    pair_cmd(radio=choice.id)
    out.print("\nAll set. Try: [bold]uvpro status[/bold]")


@identity_app.command("show")
def identity_show(as_json: JsonOpt = False) -> None:
    """Show the identity stored on this Mac.

    Example: uvpro identity show
    """
    cfg = store.load_config()
    data = {"identity": cfg.identity.model_dump() if cfg.identity else None,
            "radio": cfg.radio.model_dump() if cfg.radio else None,
            "config_file": str(store.config_path())}
    if as_json:
        emit_json(data)
        return
    if cfg.identity is None:
        out.print("No identity yet. Run: uvpro setup")
    else:
        i = cfg.identity
        out.print(f"Callsign {i.callsign}, SSID {i.ssid} ({i.full}), symbol {i.symbol}")
    out.print(f"Radio: {cfg.radio.id if cfg.radio else 'not chosen'}")
    out.print(f"[dim]Stored in {store.config_path()}[/dim]")


@identity_app.command("set")
def identity_set(
    callsign: str | None = typer.Option(None, help="Your callsign, e.g. KD9ABC."),
    ssid: int | None = typer.Option(None, help="APRS SSID 0-15."),
    symbol: str | None = typer.Option(None, help="Two-character APRS symbol, e.g. /[."),
    as_json: JsonOpt = False,
) -> None:
    """Change any part of your identity.

    Example: uvpro identity set --ssid 9 --symbol "/>"
    """
    cfg = store.load_config()
    base = cfg.identity.model_dump() if cfg.identity else {}
    if callsign is None and "callsign" not in base:
        raise UserError("No callsign stored yet; pass --callsign.")
    updates = {k: v for k, v in {"callsign": callsign, "ssid": ssid, "symbol": symbol}.items()
               if v is not None}
    try:
        cfg.identity = store.Identity(**{**base, **updates})
    except ValueError as e:
        raise UserError(str(e)) from None
    store.save_config(cfg)
    if as_json:
        emit_json(cfg.identity.model_dump())
    else:
        out.print(f"Saved {cfg.identity.full}, symbol {cfg.identity.symbol}.")
