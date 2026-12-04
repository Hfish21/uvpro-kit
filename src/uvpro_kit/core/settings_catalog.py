"""Plain-language catalogue of radio settings.

Names are benlink's `Settings` field names. Ranges come from each field's bit width in
benlink's protocol struct unless a narrower range is known. Descriptions marked "(unverified)"
are inferred from the field name and haven't been confirmed on the radio. `shared` settings are
exported into profiles. The rest are personal or per-radio (selected channels, custom location,
pairing) and stay out of shared files.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import UserError


@dataclass(frozen=True)
class SettingInfo:
    name: str
    kind: str  # "bool", "int" or "choice"
    description: str
    low: int = 0
    high: int = 1
    choices: tuple[str, ...] = ()
    shared: bool = True
    read_only: bool = False

    def allowed(self) -> str:
        if self.kind == "bool":
            return "on | off"
        if self.kind == "choice":
            return " | ".join(self.choices)
        return f"{self.low}-{self.high}"


def _b(name, desc, shared=True):
    return SettingInfo(name, "bool", desc, shared=shared)


def _i(name, desc, high, low=0, shared=True):
    return SettingInfo(name, "int", desc, low, high, shared=shared)


CATALOG: dict[str, SettingInfo] = {s.name: s for s in [
    _i("channel_a", "Selected channel slot on side A (0-based slot index)", 255, shared=False),
    _i("channel_b", "Selected channel slot on side B (0-based slot index)", 255, shared=False),
    _b("scan", "Channel scan running", shared=False),
    _i("double_channel", "Dual watch / which side is selected (unverified)", 3, shared=False),
    _i("squelch_level", "Squelch level, higher is quieter", 15),
    _b("tail_elim", "Squelch tail elimination"),
    _b("auto_relay_en", "Audio relay (manufacturer app name)"),
    _b("auto_power_on", "Power on automatically when charging (unverified)"),
    _i("mic_gain", "Microphone gain", 7),
    _i("tx_hold_time", "Transmit hold time (unverified)", 15),
    _i("tx_time_limit", "Transmit time-out timer step (unverified units)", 31),
    _i("local_speaker", "Local speaker mode (unverified)", 3),
    _i("bt_mic_gain", "Bluetooth headset microphone gain", 7),
    _b("adaptive_response", "Adaptive response (unverified)"),
    _b("dis_tone", "Disable key and prompt tones"),
    _b("power_saving_mode", "Battery power saving"),
    _i("auto_power_off", "Auto power-off step, 0 = never (unverified units)", 7),
    SettingInfo("auto_share_loc_ch", "choice",
                "Channel location beacons go out on: 'current' or a channel index (experimental)",
                choices=("current", "<channel index>"), shared=False),
    _i("hm_speaker", "Hand-mic speaker mode (unverified)", 3),
    _i("positioning_system", "GNSS systems used, bit mask (unverified)", 15),
    _i("time_offset", "Time zone offset (unverified encoding)", 63, shared=False),
    _b("use_freq_range_2", "Use the alternate frequency range (unverified)"),
    _b("ptt_lock", "Lock the PTT button"),
    _b("leading_sync_bit_en", "Leading sync bit for data (unverified)"),
    _b("pairing_at_power_on", "Enter Bluetooth pairing at power on", shared=False),
    _i("screen_timeout", "Screen timeout step (unverified units)", 31),
    _b("kiss_upload_tx_msg", "KISS: upload transmitted messages"),
    _b("kiss_en", "KISS TNC mode"),
    _b("imperial_unit", "Imperial units (miles, feet)"),
    _i("wx_mode", "NOAA weather mode preference", 3),
    _i("noaa_ch", "NOAA weather channel (0-based)", 15),
    _i("vfol_tx_power_x", "VFO 1 transmit power (unverified)", 3),
    _i("vfo2_tx_power_x", "VFO 2 transmit power (unverified)", 3),
    _b("dis_digital_mute", "Disable digital mute (unverified)"),
    _b("signaling_ecc_en", "Signalling error correction (unverified)"),
    _b("ch_data_lock", "Lock channel data against keypad edits"),
    _i("kiss_tx_delay", "KISS transmit delay", 255),
    _i("kiss_tx_tail", "KISS transmit tail", 255),
    _b("vox_en", "Voice-operated transmit (VOX)"),
    _i("vox_level", "VOX sensitivity", 7),
    _b("dis_bt_mic", "Disable the Bluetooth microphone"),
    _i("vox_delay", "VOX release delay", 7),
    _b("ns_en", "Noise suppression"),
    _i("alarm_volume", "Alarm volume", 15),
    _b("use_custom_location", "Use a fixed location instead of GPS", shared=False),
    _b("gpwpl_upload_en", "Upload GPWPL waypoint sentences (unverified)"),
    _i("vfo1_mod_freq_x", "VFO 1 modulation (unverified)", 1),
    _i("custom_location_lat", "Fixed location latitude (raw)", 2**24 - 1, shared=False),
    _i("custom_location_lon", "Fixed location longitude (raw)", 2**24 - 1, shared=False),
    _i("aghfp_call_mode", "Hands-free call mode (unverified)", 1, shared=False),
    _b("keep_aghfp_link", "Keep the hands-free link up (unverified)", shared=False),
]}

TRUE = {"on", "true", "yes", "1", "y"}
FALSE = {"off", "false", "no", "0", "n"}


def info(name: str) -> SettingInfo:
    if name not in CATALOG:
        raise UserError(f"Unknown setting '{name}'.", "See the list with: uvpro settings list")
    return CATALOG[name]


def parse_value(name: str, raw: object) -> object:
    s = info(name)
    if s.kind == "bool":
        if isinstance(raw, bool):
            return raw
        text = str(raw).strip().lower()
        if text in TRUE:
            return True
        if text in FALSE:
            return False
        raise UserError(f"{name} must be on or off, not '{raw}'.")
    if s.kind == "choice":
        text = str(raw).strip().lower()
        if text == "current":
            return "current"
        if text.isdigit():
            return int(text)
        raise UserError(f"{name} must be 'current' or a channel index, not '{raw}'.")
    try:
        value = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise UserError(f"{name} must be a whole number {s.low}-{s.high}, not '{raw}'.") from None
    if not s.low <= value <= s.high:
        raise UserError(f"{name} must be {s.low}-{s.high}, not {value}.")
    return value


def format_value(name: str, value: object) -> str:
    if CATALOG.get(name) and CATALOG[name].kind == "bool":
        return "on" if value else "off"
    return str(value)
