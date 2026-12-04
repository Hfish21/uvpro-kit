"""status"""

from __future__ import annotations

import typer

from ...core.radio import Radio
from ..common import JsonOpt, RadioOpt, emit_json, out, run_radio


def register(app: typer.Typer) -> None:
    app.command("status")(status_cmd)


async def _gather(radio: Radio) -> dict:
    info = await radio.device_info()
    st = await radio.status()
    settings = await radio.settings()
    data = {
        "model": "UV-PRO",
        "firmware": info.firmware_version,
        "regions": info.region_count,
        "channels_per_region": info.channel_count,
        "battery_percent": await radio.battery_percent(),
        "battery_volts": await radio.battery_voltage(),
        "active_region": st.curr_region + 1,
        "active_region_name": await radio.region_name(st.curr_region),
        "channel_a": settings.channel_a + 1,
        "channel_b": settings.channel_b + 1,
        "gps_locked": st.is_gps_locked,
        "transmitting": st.is_in_tx,
        "receiving": st.is_in_rx,
        "scanning": st.is_scan,
        "bands": [],
    }
    try:
        data["bands"] = [b.to_dict() for b in await radio.bands()]
    except Exception:
        pass
    return data


def status_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show the radio's model, firmware, battery, region, channel and GPS state.

    Example: uvpro status
    """
    data = run_radio(radio, _gather)
    if as_json:
        emit_json(data)
        return
    name = f" ({data['active_region_name']})" if data["active_region_name"] else ""
    out.print(f"[bold]UV-PRO[/bold] firmware {data['firmware']}")
    out.print(f"Battery     {data['battery_percent']}%  ({data['battery_volts']:.2f} V)")
    out.print(f"Region      {data['active_region']}{name}, channel A slot {data['channel_a']}, "
              f"B slot {data['channel_b']}")
    out.print(f"GPS         {'locked' if data['gps_locked'] else 'no fix'}")
    state = "transmitting" if data["transmitting"] else "receiving" if data["receiving"] else "idle"
    out.print(f"Radio       {state}{', scanning' if data['scanning'] else ''}")
    if data["bands"]:
        tx = [f"{b['low_mhz']:g}-{b['high_mhz']:g}" for b in data["bands"] if b["capability"] ==
              "fm_txrx"]
        out.print(f"TX bands    {', '.join(tx)} MHz")
