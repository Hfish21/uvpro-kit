"""status"""

from __future__ import annotations

import typer

from ...core import ops
from ..common import JsonOpt, RadioOpt, emit_json, out, run_radio


def register(app: typer.Typer) -> None:
    app.command("status")(status_cmd)


def status_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show the radio's model, firmware, battery, region, channel and GPS state.

    Example: uvpro status
    """
    data = run_radio(radio, ops.status)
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
