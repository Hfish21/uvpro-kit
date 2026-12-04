"""Tones, frequencies and the small enums users type.

CTCSS tones are floats in Hz. DCS codes are benlink `DCS(n)` where n is the octal
code's digits read as a decimal number (code 023 is n=23), normal polarity only.
"""

from __future__ import annotations

from benlink.protocol.command.rf_ch import DCS

from .errors import UserError

Tone = float | DCS | None

CTCSS_TONES = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5,
    107.2, 110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 150.0, 151.4,
    156.7, 159.8, 162.2, 165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9,
    192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 213.8, 218.1, 221.3, 225.7, 229.1, 233.6,
    237.1, 241.8, 245.5, 250.3, 254.1,
)

POWERS = ("high", "medium", "low")
BANDWIDTHS = ("wide", "narrow")
MODES = ("fm", "am")


def parse_tone(value: object) -> Tone:
    """Accepts None/'none'/'', a CTCSS number (100 or '100.0'), or DCS ('D023', 'd23')."""
    if value is None:
        return None
    if isinstance(value, DCS):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _ctcss(float(value))
    text = str(value).strip().upper()
    if text in ("", "NONE", "OFF"):
        return None
    if text.startswith("D"):
        code = text[1:].rstrip("N")
        if text.endswith("I"):
            raise UserError(f"Inverted DCS ({value}) is not supported by this tool.")
        if not code.isdigit() or any(c in "89" for c in code) or not 1 <= int(code) <= 777:
            raise UserError(f"Invalid DCS code: {value}. Use a 3-digit octal code like D023.")
        return DCS(int(code))
    try:
        return _ctcss(float(text))
    except ValueError:
        hint = "Use a CTCSS tone like 100.0 or DCS like D023."
        raise UserError(f"Invalid tone: {value}. {hint}") from None


def _ctcss(hz: float) -> float:
    hz = round(hz, 1)
    if not 67.0 <= hz <= 254.1:
        raise UserError(f"CTCSS tone {hz} is outside 67.0 to 254.1 Hz.")
    return hz


def format_tone(tone: Tone) -> str:
    if tone is None:
        return "none"
    if isinstance(tone, DCS):
        return f"D{tone.n:03d}"
    return f"{tone:.1f}"


def tone_to_yaml(tone: Tone) -> float | str:
    return tone if isinstance(tone, float) else format_tone(tone)


def parse_choice(value: str, choices: tuple[str, ...], what: str) -> str:
    """Exact match or unambiguous prefix ("h" -> "high")."""
    v = str(value).strip().lower()
    matches = [c for c in choices if c == v] or [c for c in choices if v and c.startswith(v)]
    if len(matches) == 1:
        return matches[0]
    raise UserError(f"Invalid {what}: {value}. Choose one of: {', '.join(choices)}.")


def parse_mhz(value: object, what: str = "frequency") -> float:
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise UserError(f"Invalid {what}: {value}. Give MHz, e.g. 146.520.") from None
    return round(f, 6)


def power_of(tx_at_max_power: bool, tx_at_med_power: bool) -> str:
    if tx_at_max_power:
        return "high"
    if tx_at_med_power:
        return "medium"
    return "low"


def power_flags(power: str) -> dict[str, bool]:
    return {"tx_at_max_power": power == "high", "tx_at_med_power": power == "medium"}


def format_offset(rx: float, tx: float) -> str:
    if abs(tx - rx) < 1e-6:
        return ""
    d = round(tx - rx, 6)
    return f"{d:+g}"
