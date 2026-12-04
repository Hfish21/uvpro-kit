"""Frequency bands: parse what the radio reports, or fall back to built-ins offline.

READ_FREQ_RANGE (39) reply body: big-endian u16 band edges in (low, high) pairs. The low
14 bits are whole MHz; the low edge's top 2 bits are capability (0 FM RX, 1 AM RX,
2 FM TX/RX). A zero edge ends the list, and equal-edge pairs are skipped.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

CAPABILITY = {0: "fm_rx", 1: "am_rx", 2: "fm_txrx"}


@dataclass(frozen=True)
class Band:
    low_mhz: float
    high_mhz: float
    capability: str

    @property
    def transmit(self) -> bool:
        return self.capability == "fm_txrx"

    def contains(self, mhz: float) -> bool:
        return self.low_mhz <= mhz <= self.high_mhz

    def to_dict(self) -> dict:
        return asdict(self)


# UV-PRO published coverage, used when no radio is connected. Transmit bands are the
# US amateur 2 m and 70 cm allocations; the radio receives more widely.
BUILTIN_BANDS = (
    Band(108.0, 136.0, "am_rx"),
    Band(144.0, 148.0, "fm_txrx"),
    Band(136.0, 174.0, "fm_rx"),
    Band(420.0, 450.0, "fm_txrx"),
    Band(400.0, 520.0, "fm_rx"),
)


def parse_freq_range(body: bytes) -> list[Band]:
    bands: list[Band] = []
    for i in range(0, len(body) - 3, 4):
        lo_raw = int.from_bytes(body[i : i + 2], "big")
        hi_raw = int.from_bytes(body[i + 2 : i + 4], "big")
        lo, hi = lo_raw & 0x3FFF, hi_raw & 0x3FFF
        if lo == 0:
            break
        if lo == hi:
            continue
        bands.append(Band(float(lo), float(hi), CAPABILITY.get(lo_raw >> 14, "fm_rx")))
    return bands


def can_receive(mhz: float, bands: tuple[Band, ...] | list[Band] = BUILTIN_BANDS) -> bool:
    return any(b.contains(mhz) for b in bands)


def can_transmit(mhz: float, bands: tuple[Band, ...] | list[Band] = BUILTIN_BANDS) -> bool:
    return any(b.transmit and b.contains(mhz) for b in bands)
