import pytest

from uvpro_kit.core.channels import blank
from uvpro_kit.core.snapshot import Snapshot

SETTINGS = {
    "channel_a": 0, "channel_b": 1, "scan": False, "aghfp_call_mode": 0, "double_channel": 0,
    "squelch_level": 1, "tail_elim": True, "auto_relay_en": False, "auto_power_on": True,
    "keep_aghfp_link": False, "mic_gain": 3, "tx_hold_time": 0, "tx_time_limit": 6,
    "local_speaker": 0, "bt_mic_gain": 3, "adaptive_response": False, "dis_tone": False,
    "power_saving_mode": False, "auto_power_off": 0, "auto_share_loc_ch": "current",
    "hm_speaker": 0, "positioning_system": 15, "time_offset": 40, "use_freq_range_2": False,
    "ptt_lock": False, "leading_sync_bit_en": False, "pairing_at_power_on": False,
    "screen_timeout": 20, "kiss_upload_tx_msg": False, "kiss_en": False, "imperial_unit": True,
    "wx_mode": 0, "noaa_ch": 0, "vfol_tx_power_x": 0, "vfo2_tx_power_x": 0,
    "dis_digital_mute": False, "signaling_ecc_en": False, "ch_data_lock": False,
    "kiss_tx_delay": 0, "kiss_tx_tail": 0, "vox_en": False, "vox_level": 0, "dis_bt_mic": False,
    "vox_delay": 0, "ns_en": False, "alarm_volume": 15, "use_custom_location": False,
    "gpwpl_upload_en": False, "vfo1_mod_freq_x": 0, "custom_location_lat": 0,
    "custom_location_lon": 0,
}
BEACON = {
    "max_fwd_times": 0, "time_to_live": 0, "ptt_release_send_location": False,
    "ptt_release_send_id_info": False, "ptt_release_send_bss_user_id": False,
    "should_share_location": False, "send_pwr_voltage": False, "packet_format": "BSS",
    "allow_position_check": False, "aprs_ssid": 0, "location_share_interval": 300,
    "bss_user_id": 0, "ptt_release_id_info": "ABCD", "beacon_message": "", "aprs_symbol": "",
    "aprs_callsign": "",
}
FACTORY_CH0 = {
    "channel_id": 0, "tx_mod": "FM", "tx_freq": 144.625, "rx_mod": "FM", "rx_freq": 144.625,
    "tx_sub_audio": None, "rx_sub_audio": None, "scan": True, "tx_at_max_power": False,
    "talk_around": False, "bandwidth": "WIDE", "pre_de_emph_bypass": False, "sign": True,
    "tx_at_med_power": True, "tx_disable": False, "fixed_freq": False, "fixed_bandwidth": False,
    "fixed_tx_power": False, "mute": False, "name": "",
}


@pytest.fixture
def snap() -> Snapshot:
    regions = [[blank(s) for s in range(30)] for _ in range(6)]
    regions[0][0] = dict(FACTORY_CH0)
    return Snapshot(
        taken_at="2026-12-03T20:00:00-05:00", active_region=1,
        region_names=[""] * 6, regions=regions,
        settings=dict(SETTINGS), beacon=dict(BEACON), aprs_path="", buttons=[],
    )


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("UVPRO_HOME", str(tmp_path / "home"))
