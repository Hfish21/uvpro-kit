"""Group position-sharing presets.

| Preset | Channel | Format | Path |
| --- | --- | --- | --- |
| `standard` | 144.390 | APRS | `WIDE1-1,WIDE2-1`; reaches the APRS network and aprs.fi |
| `private` | your simplex frequency | APRS | none; radio-to-radio only |
| `bss` | your frequency | BSS | none; Benshi's own format, Benshi radios only |

Beacons go out on the radio's current channel (`auto_share_loc_ch = current`, verified), so a
preset puts the beacon channel in a slot and selects it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .bands import BUILTIN_BANDS, Band, can_transmit
from .channels import ChannelSpec, from_spec
from .errors import UserError
from .snapshot import Snapshot
from .store import Identity

MODES = ("standard", "private", "bss", "off")
# The radio stores the APRS path in 10 bytes; region 3's name occupies the next 10 bytes of the
# same memory (verified on firmware 144). A longer path spills into, and is cut short by, that
# name, so a path over 10 bytes owns region 3's name.
PATH_BYTES = 10
SHARED_REGION = 2  # 0-based: region 3
STANDARD_PATH = "WIDE1-1,WIDE2-1"


def path_spill(path: str | None) -> str | None:
    """What region 3's name must read while `path` is set, or None if the path fits."""
    if path is None:
        return None
    raw = path.encode("utf-8")
    if len(raw) <= PATH_BYTES:
        return None
    return raw[PATH_BYTES : PATH_BYTES + 10].decode("utf-8", "ignore")


REGION3_HINT = ("Use a path of 10 characters or fewer (e.g. `uvpro aprs path WIDE1-1`), or "
                "leave region 3 unnamed.")
STANDARD_FREQ = 144.390
MESSAGE_LEN = 18
DEFAULT_INTERVAL = 300
DEFAULT_SLOT = 29  # slot 30 as the user counts


@dataclass
class AprsPlan:
    mode: str
    frequency: float | None = None
    region: int | None = None  # 0-based; None = active region
    slot: int = DEFAULT_SLOT  # 0-based
    interval: int = DEFAULT_INTERVAL
    message: str = ""
    path: str | None = None
    channel_name: str | None = None
    enabled: bool = True  # False: set everything up but don't beacon (or select the channel)


def fill(text: str, identity: Identity) -> str:
    return (text.replace("{callsign}", identity.callsign)
                .replace("{ssid}", str(identity.ssid))
                .replace("{symbol}", identity.symbol))


def check(plan: AprsPlan, bands: tuple[Band, ...] | list[Band] = BUILTIN_BANDS) -> list[str]:
    errors = []
    if plan.mode not in MODES:
        errors.append(f"mode must be one of {', '.join(MODES)}")
        return errors
    if plan.mode == "off":
        return errors
    if plan.mode in ("private", "bss") and plan.frequency is None:
        errors.append(f"frequency is required for mode {plan.mode}")
    freq = plan.frequency or STANDARD_FREQ
    if not can_transmit(freq, bands):
        errors.append(f"frequency {freq:.4f} MHz is outside the radio's transmit bands")
    if plan.interval % 10 or not 10 <= plan.interval <= 2550:
        errors.append("interval must be a multiple of 10 seconds between 10 and 2550")
    if not 0 <= plan.slot < 30:
        errors.append("slot must be 1-30")
    if plan.region is not None and not 0 <= plan.region < 6:
        errors.append("region must be 1-6")
    return errors


def apply_plan(desired: Snapshot, plan: AprsPlan, identity: Identity) -> Snapshot:
    """Mutate `desired` so the radio shares position as `plan` describes."""
    if errors := check(plan):
        raise UserError("APRS settings are invalid: " + "; ".join(errors))
    beacon = desired.beacon
    if plan.mode == "off":
        beacon["should_share_location"] = False
        return desired
    message = fill(plan.message, identity)
    if len(message.encode("utf-8")) > MESSAGE_LEN:
        raise UserError(f"Beacon message '{message}' is longer than {MESSAGE_LEN} characters.")
    freq = plan.frequency if plan.frequency is not None else STANDARD_FREQ
    region = desired.active_region if plan.region is None else plan.region
    is_bss = plan.mode == "bss"
    name = plan.channel_name or ("BSS" if is_bss else "APRS")
    existing = desired.regions[region][plan.slot]
    if abs(float(existing.get("rx_freq") or 0) - freq) > 1e-6:
        spec = ChannelSpec(name=name, rx=freq, tx=freq, power="high", bandwidth="wide")
        desired.regions[region][plan.slot] = from_spec(spec, plan.slot, existing)
    beacon.update(
        packet_format="BSS" if is_bss else "APRS",
        aprs_callsign=identity.callsign,
        aprs_ssid=identity.ssid,
        aprs_symbol=identity.symbol,
        should_share_location=plan.enabled,
        location_share_interval=plan.interval,
        beacon_message=message,
    )
    desired.settings["auto_share_loc_ch"] = "current"
    if plan.enabled:
        # Beacons go out on the current channel, so select the beacon channel.
        desired.settings["channel_a"] = plan.slot
        desired.active_region = region
    if plan.path is not None:
        desired.aprs_path = plan.path
    else:
        desired.aprs_path = STANDARD_PATH if plan.mode == "standard" else ""
    return desired


def beacon_channel(snap: Snapshot) -> tuple[int, int] | None:
    """(region, slot) of the position-sharing channel, 0-based, or None if not set up."""
    b = snap.beacon
    if not b.get("aprs_callsign"):
        return None
    if b.get("should_share_location"):
        slot = snap.settings.get("channel_a", 0)
        if snap.regions[snap.active_region][slot].get("rx_freq"):
            return snap.active_region, slot
    # The active region's APRS channel first, so `aprs on` doesn't change region.
    order = [snap.active_region] + [r for r in range(len(snap.regions)) if r != snap.active_region]
    for r in order:
        for s, d in enumerate(snap.regions[r]):
            if d.get("name") in ("APRS", "BSS") and d.get("rx_freq"):
                return r, s
    return None


def describe(snap: Snapshot) -> dict:
    b, s = snap.beacon, snap.settings
    active = snap.regions[snap.active_region][s.get("channel_a", 0)] if snap.regions else {}
    return {
        "sharing": "on" if b.get("should_share_location") else "off",
        "format": b.get("packet_format"),
        "identity": f"{b.get('aprs_callsign')}-{b.get('aprs_ssid')}" if b.get("aprs_callsign")
        else "",
        "symbol": b.get("aprs_symbol"),
        "interval_s": b.get("location_share_interval"),
        "message": b.get("beacon_message"),
        "path": snap.aprs_path,
        "beacon_channel": s.get("auto_share_loc_ch"),
        "active_region": snap.active_region + 1,
        "active_slot": s.get("channel_a", 0) + 1,
        "active_frequency": active.get("rx_freq"),
    }
