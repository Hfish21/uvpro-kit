"""A friendly view of a channel, and building benlink channel dumps from one.

Channel dumps are benlink `Channel.model_dump(mode="json")` dicts, the form snapshots
store. `ChannelSpec` is what people edit: name, frequencies, tones, power, bandwidth.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from benlink.command import Channel

from .errors import UserError
from .tones import (
    Tone,
    format_tone,
    parse_tone,
    power_flags,
    power_of,
)

NAME_LEN = 10

BLANK: dict = {
    "tx_mod": "FM", "tx_freq": 0.0, "rx_mod": "FM", "rx_freq": 0.0,
    "tx_sub_audio": None, "rx_sub_audio": None, "scan": False, "tx_at_max_power": False,
    "talk_around": False, "bandwidth": "NARROW", "pre_de_emph_bypass": False, "sign": False,
    "tx_at_med_power": False, "tx_disable": False, "fixed_freq": False,
    "fixed_bandwidth": False, "fixed_tx_power": False, "mute": False, "name": "",
}


@dataclass
class ChannelSpec:
    name: str
    rx: float
    tx: float
    tx_tone: Tone = None
    rx_tone: Tone = None
    power: str = "high"
    bandwidth: str = "wide"
    mode: str = "fm"
    scan: bool = False
    tx_disable: bool = False

    def view(self) -> dict:
        d = asdict(self)
        d["tx_tone"] = format_tone(self.tx_tone)
        d["rx_tone"] = format_tone(self.rx_tone)
        return d


def is_empty(dump: dict) -> bool:
    return not dump.get("rx_freq") and not dump.get("tx_freq")


def blank(slot: int) -> dict:
    return {"channel_id": slot, **BLANK}


def _tone_from_dump(v) -> Tone:
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        return parse_tone(f"D{int(v[0]):03d}")
    if isinstance(v, dict):
        return parse_tone(f"D{int(v['n']):03d}")
    return float(v)


def _tone_to_dump(t: Tone):
    if t is None:
        return None
    if isinstance(t, float):
        return t
    return [t.n]


def to_spec(dump: dict) -> ChannelSpec | None:
    if is_empty(dump):
        return None
    return ChannelSpec(
        name=dump.get("name", ""),
        rx=round(float(dump["rx_freq"]), 6),
        tx=round(float(dump["tx_freq"]), 6),
        tx_tone=_tone_from_dump(dump.get("tx_sub_audio")),
        rx_tone=_tone_from_dump(dump.get("rx_sub_audio")),
        power=power_of(dump.get("tx_at_max_power", False), dump.get("tx_at_med_power", False)),
        bandwidth=str(dump.get("bandwidth", "NARROW")).lower(),
        mode=str(dump.get("rx_mod", "FM")).lower(),
        scan=bool(dump.get("scan", False)),
        tx_disable=bool(dump.get("tx_disable", False)),
    )


def from_spec(spec: ChannelSpec, slot: int, base: dict | None = None) -> dict:
    """Build a channel dump. Flags the spec doesn't model are kept from `base`."""
    if len(spec.name.encode("utf-8")) > NAME_LEN:
        raise UserError(f"Channel name '{spec.name}' is longer than {NAME_LEN} characters.")
    dump = dict(base) if base and not is_empty(base) else blank(slot)
    mode = spec.mode.upper()
    dump.update(
        channel_id=slot,
        name=spec.name,
        rx_freq=round(spec.rx, 6),
        tx_freq=round(spec.tx, 6),
        rx_mod=mode,
        tx_mod=mode,
        tx_sub_audio=_tone_to_dump(spec.tx_tone),
        rx_sub_audio=_tone_to_dump(spec.rx_tone),
        bandwidth=spec.bandwidth.upper(),
        scan=spec.scan,
        tx_disable=spec.tx_disable,
        **power_flags(spec.power),
    )
    return dump


def to_channel(dump: dict) -> Channel:
    return Channel.model_validate(dump)


def normalise(dump: dict) -> dict:
    """Round-trip through benlink so dumps compare equal regardless of origin. Frequencies are
    rounded to 1 Hz, the radio's own resolution."""
    d = to_channel(dump).model_dump(mode="json")
    d["rx_freq"], d["tx_freq"] = round(d["rx_freq"], 6), round(d["tx_freq"], 6)
    return d
