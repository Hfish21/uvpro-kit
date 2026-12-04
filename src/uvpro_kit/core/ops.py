"""Operations shared by the CLI and the MCP server.

Write operations return a `build(current) -> desired` function for `changes.write_session`.
Regions and slots here are numbered the way people count them: regions 1-6, slots 1-30.
"""

from __future__ import annotations

from collections.abc import Callable

from benlink.protocol.command.pf import PFActionType, PFEffectType

from . import aprs as aprs_mod
from . import profile as prof
from . import settings_catalog
from .bands import Band
from .channels import NAME_LEN, ChannelSpec, blank, from_spec, to_spec
from .errors import UserError
from .radio import Radio
from .snapshot import Snapshot
from .store import Identity
from .tones import BANDWIDTHS, MODES, POWERS, format_offset, parse_choice, parse_mhz, parse_tone

Build = Callable[[Snapshot], Snapshot]

EFFECTS = [e.name.lower() for e in PFEffectType]
ACTIONS = [a.name.lower() for a in PFActionType if a.name != "INVALID"]


# ---- numbering ----------------------------------------------------------------------------

def region_index(region: int | None, active: int) -> int:
    """1-6 (or None for the active region) to 0-based."""
    if region is None:
        return active
    if not 1 <= region <= 6:
        raise UserError(f"Region must be 1-6, not {region}.")
    return region - 1


def slot_index(slot: int) -> int:
    if not 1 <= slot <= 30:
        raise UserError(f"Slot must be 1-30, not {slot}.")
    return slot - 1


# ---- reads --------------------------------------------------------------------------------

async def read_region(radio: Radio, region: int | None) -> tuple[int, list[dict]]:
    """Channel dumps of one region (1-based, None = active). Returns (0-based region, dumps)."""
    r = region_index(region, await radio.active_region())
    async with radio.in_region(r):
        dumps = [c.model_dump(mode="json") for c in await radio.channels()]
    return r, dumps


def channel_rows(dumps: list[dict], include_empty: bool = False) -> list[dict]:
    rows = []
    for s, d in enumerate(dumps):
        spec = to_spec(d)
        if spec is None:
            if include_empty:
                rows.append({"slot": s + 1, "empty": True})
            continue
        rows.append({"slot": s + 1, **spec.view(), "offset": format_offset(spec.rx, spec.tx)})
    return rows


async def status(radio: Radio) -> dict:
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


# ---- writes (build functions) -------------------------------------------------------------

def set_channel(
    slot: int,
    region: int | None = None,
    *,
    name: str | None = None,
    rx: float | None = None,
    tx: float | None = None,
    offset: float | None = None,
    tone: str | float | None = None,
    rx_tone: str | float | None = None,
    power: str | None = None,
    bandwidth: str | None = None,
    mode: str | None = None,
    scan: bool | None = None,
) -> Build:
    """Create or edit one channel; fields left as None keep their current value."""
    s = slot_index(slot)
    if tx is not None and offset is not None:
        raise UserError("Give tx or offset, not both.")

    def build(current: Snapshot) -> Snapshot:
        r = region_index(region, current.active_region)
        existing = to_spec(current.regions[r][s])
        if existing is None and rx is None:
            raise UserError(f"Slot {slot} is empty; give at least rx to create a channel.")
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

    return build


def clear_channel(slot: int, region: int | None = None) -> Build:
    s = slot_index(slot)

    def build(current: Snapshot) -> Snapshot:
        r = region_index(region, current.active_region)
        current.regions[r][s] = blank(s)
        return current

    return build


def replace_region(specs: list[ChannelSpec], region: int | None = None) -> Build:
    """Replace a whole region with `specs` in slot order (used by CSV import)."""
    if len(specs) > 30:
        raise UserError("A region holds at most 30 channels.")

    def build(current: Snapshot) -> Snapshot:
        r = region_index(region, current.active_region)
        slots = [blank(i) for i in range(30)]
        for i, spec in enumerate(specs):
            slots[i] = from_spec(spec, i, current.regions[r][i])
        current.regions[r] = slots
        return current

    return build


def rename_region(region: int, name: str) -> Build:
    r = region_index(region, 0)
    if len(name.encode("utf-8")) > NAME_LEN:
        raise UserError(f"Region names are at most {NAME_LEN} characters.")

    def build(current: Snapshot) -> Snapshot:
        current.region_names[r] = name
        return current

    return build


def set_settings(updates: dict[str, object]) -> Build:
    parsed = {name: settings_catalog.parse_value(name, value) for name, value in updates.items()}

    def build(current: Snapshot) -> Snapshot:
        current.settings.update(parsed)
        return current

    return build


def aprs_setup(identity: Identity, *, mode: str, freq: float | None = None,
               region: int | None = None, slot: int = 30,
               interval: int = aprs_mod.DEFAULT_INTERVAL, message: str = "",
               path: str | None = None, enabled: bool = True) -> Build:
    plan = aprs_mod.AprsPlan(
        mode=mode, frequency=freq, region=None if region is None else region_index(region, 0),
        slot=slot_index(slot), interval=interval, message=message, path=path, enabled=enabled,
    )
    if errors := aprs_mod.check(plan):
        raise UserError("APRS settings are invalid: " + "; ".join(errors))
    return lambda current: aprs_mod.apply_plan(current, plan, identity)


def set_sharing(on: bool) -> Build:
    def build(current: Snapshot) -> Snapshot:
        if on:
            found = aprs_mod.beacon_channel(current)
            if found is None:
                raise UserError("Position sharing isn't set up yet.",
                                "Run: uvpro aprs setup --mode standard")
            # Beacons go out on the selected channel, so select the APRS one.
            current.active_region, current.settings["channel_a"] = found
        current.beacon["should_share_location"] = on
        return current

    return build


def set_aprs_path(path: str) -> Build:
    def build(current: Snapshot) -> Snapshot:
        current.aprs_path = path
        return current

    return build


def effect_name(name: str) -> str:
    n = name.strip().lower().replace("-", "_")
    if n not in EFFECTS:
        raise UserError(f"Unknown function '{name}'.", "Choices: " + ", ".join(EFFECTS))
    return n


def set_button(button: int, action: str, effect: str) -> Build:
    eff, act = effect_name(effect), action.strip().lower()

    def build(current: Snapshot) -> Snapshot:
        if current.buttons is None:
            raise UserError("Couldn't read the button table from this radio.")
        for b in current.buttons:
            if b["button"] == button and b["action"] == act:
                b["effect"] = eff
                return current
        raise UserError(f"Button {button} has no '{action}' press slot.",
                        "See the slots with: uvpro buttons list")

    return build


def restore(target: Snapshot) -> Build:
    def build(current: Snapshot) -> Snapshot:
        desired = target.copy_deep()
        if desired.aprs_path is None:
            desired.aprs_path = current.aprs_path
        if desired.buttons is None:
            desired.buttons = current.buttons
        return desired

    return build


def apply_profile(p: prof.Profile, identity: Identity | None, bands: list[Band] | tuple) -> Build:
    return lambda current: prof.to_desired(current, p, identity, bands)
