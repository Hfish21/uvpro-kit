"""position, watch, volume, fm"""

from __future__ import annotations

import asyncio
import json

import typer
from benlink.command import ChannelChangedEvent, SettingsChangedEvent, StatusChangedEvent

from ...core import store
from ...core.errors import UserError
from ...core.radio import Radio
from ..common import JsonOpt, RadioOpt, connected, emit_json, out, run_radio

fm_app = typer.Typer(help="The built-in FM broadcast receiver.", no_args_is_help=True)


def register(app: typer.Typer) -> None:
    app.command("position")(position_cmd)
    app.command("watch")(watch_cmd)
    app.command("volume")(volume_cmd)
    app.add_typer(fm_app, name="fm")


def position_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show the radio's GPS position.

    Example: uvpro position
    """
    pos = run_radio(radio, lambda rd: rd.position())
    if as_json:
        emit_json(pos.model_dump(mode="json") if pos else {"fix": False})
        return
    if pos is None:
        out.print("No GPS fix. Take the radio outside or near a window and try again.")
        return
    out.print(f"{pos.latitude:.5f}, {pos.longitude:.5f}"
              + (f"  altitude {pos.altitude} m" if pos.altitude is not None else "")
              + f"  ({pos.time.astimezone():%H:%M:%S})")


def watch_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Print what the radio does as it happens (transmit, receive, channel changes) until Ctrl-C.

    Example: uvpro watch
    """
    def show(kind: str, data: dict) -> None:
        if as_json:
            print(json.dumps({"event": kind, **data}), flush=True)
        else:
            out.print(f"[bold]{kind}[/bold] " + ", ".join(f"{k}={v}" for k, v in data.items()))

    def handler(ev) -> None:
        if isinstance(ev, StatusChangedEvent):
            s = ev.status
            show("status", {"tx": s.is_in_tx, "rx": s.is_in_rx, "squelch_open": s.is_sq,
                            "region": s.curr_region + 1, "channel": s.curr_ch_id + 1,
                            "rssi": s.rssi})
        elif isinstance(ev, ChannelChangedEvent):
            show("channel", {"slot": ev.channel.channel_id + 1, "name": ev.channel.name})
        elif isinstance(ev, SettingsChangedEvent):
            show("settings", {"channel_a": ev.settings.channel_a + 1})

    async def main():
        async with connected(radio) as rd:
            rd.link.on_event(handler)
            await rd.link.conn.enable_event("HT_STATUS_CHANGED")
            if not as_json:
                out.print("[dim]Watching. Press Ctrl-C to stop.[/dim]")
            while True:
                await asyncio.sleep(1)

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


def volume_cmd(level: int | None = typer.Argument(None, help="0-15. Omit to show the current "
                                                                 "level."),
               radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show or set the speaker volume.

    Example: uvpro volume 6
    """
    if level is not None and not 0 <= level <= 15:
        raise UserError("Volume is 0-15.")

    async def go(rd: Radio):
        if level is not None:
            await rd.set_volume(level)
        return await rd.volume()

    now = run_radio(radio, go)
    if level is not None:
        store.append_log(f"volume {level}", None, "ok", [f"Volume -> {now}"])
    if as_json:
        emit_json({"volume": now})
    else:
        out.print(f"Volume {now}")


def _fm(radio, fn, as_json, logline: str | None = None):
    async def go(rd: Radio):
        if fn:
            await fn(rd)
            await asyncio.sleep(0.5)
        return await rd.fm_status()

    st = run_radio(radio, go)
    if logline:
        store.append_log(logline, None, "ok", [logline])
    if as_json:
        emit_json(st.__dict__)
    else:
        out.print(f"FM radio {'on' if st.on else 'off'}, {st.mhz:.1f} MHz"
                  + (" (seeking)" if st.seeking else ""))


@fm_app.command("status")
def fm_status(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show whether FM is on and its frequency.

    Example: uvpro fm status
    """
    _fm(radio, None, as_json)


@fm_app.command("on")
def fm_on(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Turn the FM receiver on.

    Example: uvpro fm on
    """
    _fm(radio, lambda rd: rd.fm_power(True), as_json, "fm on")


@fm_app.command("off")
def fm_off(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Turn the FM receiver off.

    Example: uvpro fm off
    """
    _fm(radio, lambda rd: rd.fm_power(False), as_json, "fm off")


@fm_app.command("tune")
def fm_tune(mhz: float = typer.Argument(..., help="Station frequency, 76-108 MHz."),
            radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Tune the FM receiver to a station.

    Example: uvpro fm tune 101.5
    """
    if not 76 <= mhz <= 108:
        raise UserError("FM broadcast is 76-108 MHz.")
    _fm(radio, lambda rd: rd.fm_tune(mhz), as_json, f"fm tune {mhz}")


@fm_app.command("seek")
def fm_seek(direction: str = typer.Argument("up", help="up or down."),
            radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Seek to the next FM station up or down.

    Example: uvpro fm seek down
    """
    if direction not in ("up", "down"):
        raise UserError("Direction is up or down.")
    _fm(radio, lambda rd: rd.fm_seek(direction == "up"), as_json, f"fm seek {direction}")
