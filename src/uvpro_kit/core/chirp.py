"""CHIRP CSV import and export for one region (30 slots)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from benlink.protocol.command.rf_ch import DCS

from .channels import NAME_LEN, ChannelSpec
from .errors import UserError
from .tones import Tone, format_tone, parse_tone

HEADER = [
    "Location", "Name", "Frequency", "Duplex", "Offset", "Tone", "rToneFreq", "cToneFreq",
    "DtcsCode", "DtcsPolarity", "RxDtcsCode", "CrossMode", "Mode", "TStep", "Skip", "Power",
    "Comment", "URCALL", "RPT1CALL", "RPT2CALL", "DVCODE",
]
SLOTS = 30
SPLIT_THRESHOLD_MHZ = 70.0
# CHIRP's CSV wants power in watts and maps it to the nearest level the target radio has.
WATTS = {"high": "5.0W", "medium": "2.0W", "low": "1.0W"}


@dataclass
class Skipped:
    row: int  # 1-based data row number, as a spreadsheet shows it (header is row 1)
    name: str
    reason: str


@dataclass
class ImportResult:
    channels: list[ChannelSpec]
    skipped: list[Skipped]


def _f(row: dict, key: str) -> float | None:
    v = (row.get(key) or "").strip()
    return float(v) if v else None


def _dcs(code: str) -> DCS:
    return parse_tone(f"D{code.strip().zfill(3)}")  # type: ignore[return-value]


def _tones(row: dict) -> tuple[Tone, Tone]:
    mode = (row.get("Tone") or "").strip()
    r_tone = _f(row, "rToneFreq") or 88.5
    c_tone = _f(row, "cToneFreq") or 88.5
    dtcs = (row.get("DtcsCode") or "023").strip()
    rx_dtcs = (row.get("RxDtcsCode") or "").strip() or dtcs
    polarity = (row.get("DtcsPolarity") or "NN").strip().upper()
    if mode in ("DTCS", "Cross") and "R" in polarity:
        raise ValueError("inverted DCS polarity is not supported")
    if mode == "":
        return None, None
    if mode == "Tone":
        return parse_tone(r_tone), None
    if mode == "TSQL":
        return parse_tone(c_tone), parse_tone(c_tone)
    if mode == "DTCS":
        return _dcs(dtcs), _dcs(rx_dtcs)
    if mode == "Cross":
        cross = (row.get("CrossMode") or "Tone->Tone").strip()
        table = {
            "Tone->Tone": (parse_tone(r_tone), parse_tone(c_tone)),
            "Tone->DTCS": (parse_tone(r_tone), _dcs(rx_dtcs)),
            "DTCS->Tone": (_dcs(dtcs), parse_tone(c_tone)),
            "DTCS->DTCS": (_dcs(dtcs), _dcs(rx_dtcs)),
            "->Tone": (None, parse_tone(c_tone)),
            "->DTCS": (None, _dcs(rx_dtcs)),
            "DTCS->": (_dcs(dtcs), None),
            "Tone->": (parse_tone(r_tone), None),
        }
        if cross not in table:
            raise ValueError(f"cross mode {cross} is not supported")
        return table[cross]
    raise ValueError(f"tone mode {mode} is not supported")


def _power(text: str) -> str:
    t = (text or "").strip().upper()
    if not t:
        return "high"
    if t[0] in "HML":
        return {"H": "high", "M": "medium", "L": "low"}[t[0]]
    try:
        watts = float(t.rstrip("W"))
    except ValueError:
        return "high"
    return "high" if watts >= 4 else "medium" if watts >= 2 else "low"


def parse_row(row: dict) -> ChannelSpec:
    rx = _f(row, "Frequency")
    if not rx:
        raise ValueError("no frequency")
    mode = (row.get("Mode") or "FM").strip().upper()
    if mode not in ("FM", "NFM", "AM"):
        raise ValueError(f"mode {mode} is not supported by the UV-PRO")
    duplex = (row.get("Duplex") or "").strip().lower()
    offset = _f(row, "Offset") or 0.0
    tx_disable = False
    if duplex == "+":
        tx = rx + offset
    elif duplex == "-":
        tx = rx - offset
    elif duplex == "split":
        tx = offset
    elif duplex == "off":
        tx, tx_disable = rx, True
    else:
        tx = rx
    tx_tone, rx_tone = _tones(row)
    return ChannelSpec(
        name=(row.get("Name") or "").strip(),
        rx=round(rx, 6),
        tx=round(tx, 6),
        tx_tone=tx_tone,
        rx_tone=rx_tone,
        power=_power(row.get("Power", "")),
        bandwidth="narrow" if mode == "NFM" else "wide",
        mode="am" if mode == "AM" else "fm",
        scan=(row.get("Skip") or "").strip().upper() != "S",
        tx_disable=tx_disable,
    )


def import_csv(text: str, truncate_names: bool = False) -> ImportResult:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames or "Frequency" not in reader.fieldnames:
        raise UserError("This doesn't look like a CHIRP CSV (no Frequency column).")
    channels: list[ChannelSpec] = []
    skipped: list[Skipped] = []
    for n, row in enumerate(reader, start=2):
        name = (row.get("Name") or "").strip()
        try:
            spec = parse_row(row)
        except (ValueError, UserError) as e:
            msg = e.message if isinstance(e, UserError) else str(e)
            skipped.append(Skipped(n, name, msg))
            continue
        if len(spec.name.encode("utf-8")) > NAME_LEN:
            if not truncate_names:
                skipped.append(Skipped(n, name, f"name longer than {NAME_LEN} characters "
                                                "(use --truncate-names)"))
                continue
            spec.name = spec.name.encode("utf-8")[:NAME_LEN].decode("utf-8", "ignore")
        if len(channels) >= SLOTS:
            skipped.append(Skipped(n, name, f"region is full ({SLOTS} channels)"))
            continue
        channels.append(spec)
    return ImportResult(channels, skipped)


def _tone_columns(tx: Tone, rx: Tone) -> dict:
    cols = {"Tone": "", "rToneFreq": "88.5", "cToneFreq": "88.5", "DtcsCode": "023",
            "DtcsPolarity": "NN", "RxDtcsCode": "023", "CrossMode": "Tone->Tone"}
    if tx is None and rx is None:
        return cols
    if isinstance(tx, float) and rx is None:
        return {**cols, "Tone": "Tone", "rToneFreq": f"{tx:.1f}"}
    if isinstance(tx, float) and tx == rx:
        return {**cols, "Tone": "TSQL", "cToneFreq": f"{tx:.1f}"}
    if isinstance(tx, DCS) and isinstance(rx, DCS) and tx == rx:
        return {**cols, "Tone": "DTCS", "DtcsCode": f"{tx.n:03d}", "RxDtcsCode": f"{rx.n:03d}"}

    def side(t: Tone) -> str:
        return "" if t is None else "DTCS" if isinstance(t, DCS) else "Tone"

    cols.update(Tone="Cross", CrossMode=f"{side(tx)}->{side(rx)}")
    if isinstance(tx, float):
        cols["rToneFreq"] = f"{tx:.1f}"
    if isinstance(tx, DCS):
        cols["DtcsCode"] = f"{tx.n:03d}"
    if isinstance(rx, float):
        cols["cToneFreq"] = f"{rx:.1f}"
    if isinstance(rx, DCS):
        cols["RxDtcsCode"] = f"{rx.n:03d}"
    return cols


def export_csv(slots: list[ChannelSpec | None]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=HEADER, lineterminator="\n")
    w.writeheader()
    for i, spec in enumerate(slots):
        if spec is None:
            continue
        diff = round(spec.tx - spec.rx, 6)
        if spec.tx_disable:
            duplex, offset = "off", 0.0
        elif diff == 0:
            duplex, offset = "", 0.0
        elif abs(diff) < SPLIT_THRESHOLD_MHZ:
            duplex, offset = ("+" if diff > 0 else "-"), abs(diff)
        else:
            duplex, offset = "split", spec.tx
        mode = "AM" if spec.mode == "am" else "NFM" if spec.bandwidth == "narrow" else "FM"
        w.writerow({
            "Location": i + 1, "Name": spec.name, "Frequency": f"{spec.rx:.6f}",
            "Duplex": duplex, "Offset": f"{offset:.6f}",
            **_tone_columns(spec.tx_tone, spec.rx_tone),
            "Mode": mode, "TStep": "5.00", "Skip": "" if spec.scan else "S",
            "Power": WATTS[spec.power], "Comment": "", "URCALL": "", "RPT1CALL": "",
            "RPT2CALL": "", "DVCODE": "",
        })
    return out.getvalue()


__all__ = ["import_csv", "export_csv", "ImportResult", "Skipped", "format_tone"]
