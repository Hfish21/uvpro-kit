from pathlib import Path

import pytest

from uvpro_kit.core import profile as prof
from uvpro_kit.core.changes import diff
from uvpro_kit.core.errors import UserError
from uvpro_kit.core.store import Identity

EXAMPLE = Path(__file__).parents[1] / "src" / "uvpro_kit" / "reference" / "moab.uvpro.yaml"
ME = Identity(callsign="KD9ABC", ssid=7)
FRIEND = Identity(callsign="N0XYZ", ssid=9, symbol="/j")


def write(tmp_path, text):
    p = tmp_path / "p.uvpro.yaml"
    p.write_text(text)
    return p


def test_example_is_valid():
    assert prof.problems(prof.load(EXAMPLE), ME) == []


def test_receive_only_needs_flag(tmp_path):
    p = write(tmp_path, "uvpro_profile: 1\nregions:\n  - region: 1\n    channels:\n"
                        "      - name: WX\n        rx: 162.4\n")
    assert any("rx_only" in e for e in prof.problems(prof.load(p), ME))


def test_all_problems_listed_together(tmp_path):
    p = write(tmp_path, """
uvpro_profile: 1
regions:
  - region: 1
    name: WAY TOO LONG NAME
    channels:
      - name: OK
        rx: 146.52
        tone: D089
      - name: "{nope}"
        rx: 900.0
settings:
  squelch_level: 99
  not_a_setting: 1
""")
    problems = prof.problems(prof.load(p), ME)
    text = "\n".join(problems)
    assert "regions[0].name" in text
    assert "Invalid DCS" in text
    assert "unknown placeholder {nope}" in text
    assert "900.0000 MHz is outside the radio's receive range" in text
    assert "settings.squelch_level" in text and "settings.not_a_setting" in text
    assert len(problems) >= 6


def test_unknown_key_and_newer_schema(tmp_path):
    with pytest.raises(UserError, match="Extra inputs"):
        prof.load(write(tmp_path, "uvpro_profile: 1\nregionz: []\n"))
    with pytest.raises(UserError, match="format 2"):
        prof.load(write(tmp_path, "uvpro_profile: 2\n"))
    with pytest.raises(UserError, match="missing"):
        prof.load(write(tmp_path, "name: x\n"))


def test_apply_fills_identity_and_replaces_region(snap):
    desired = prof.to_desired(snap, prof.load(EXAMPLE), FRIEND)
    names = [d["name"] for d in desired.regions[1] if d["rx_freq"]]
    assert names[:5] == ["TRAIL 1", "TRAIL 2", "TRAIL 3", "MOAB RPT", "LASAL RPT"]
    assert desired.region_names[1] == "MOAB"
    assert desired.beacon["aprs_callsign"] == "N0XYZ" and desired.beacon["aprs_ssid"] == 9
    assert desired.beacon["beacon_message"] == "N0XYZ Moab crew"
    assert desired.aprs_path == "WIDE1-1,WIDE2-1"
    assert desired.active_region == 1 and desired.settings["channel_a"] == 29
    assert desired.regions[0] == snap.regions[0]  # unlisted region untouched


def test_apply_twice_is_no_change(snap):
    p = prof.load(EXAMPLE)
    once = prof.to_desired(snap, p, ME)
    assert diff(once, prof.to_desired(once, p, ME)) == []


def test_export_round_trip(snap, tmp_path):
    once = prof.to_desired(snap, prof.load(EXAMPLE), ME)
    exported = prof.export(once, ME, regions=[2])
    text = prof.dump_yaml(exported)
    assert "KD9ABC" not in text and "{callsign}" in text
    reloaded = prof.load(write(tmp_path, text))
    assert prof.problems(reloaded, ME) == []
    again = prof.to_desired(once, reloaded, ME)
    assert diff(once, again) == []
    assert prof.export(again, ME, regions=[2]) == exported


def test_needs_identity(snap):
    with pytest.raises(UserError, match="callsign"):
        prof.to_desired(snap, prof.load(EXAMPLE), None)


def test_long_path_reserves_region_3(tmp_path, snap):
    from uvpro_kit.core.changes import diff, reconcile

    named = write(tmp_path, "uvpro_profile: 1\nregions:\n  - region: 3\n    name: CAMP\n"
                            "aprs:\n  mode: standard\n  region: 1\n")
    assert any("region 3 can't be named" in e for e in prof.problems(prof.load(named), ME))
    want = snap.copy_deep()
    want.aprs_path = "WIDE1-1,WIDE2-1"
    reconcile(snap, want)
    assert want.region_names[2] == "DE2-1"
    assert {c.kind for c in diff(snap, want)} == {"region_name", "aprs_path"}
    bad = snap.copy_deep()
    bad.aprs_path, bad.region_names[2] = "WIDE1-1,WIDE2-1", "CAMP"
    with pytest.raises(UserError, match="Region 3"):
        reconcile(snap, bad)


def test_aprs_configured_but_off(tmp_path, snap):
    p = write(tmp_path, "uvpro_profile: 1\naprs:\n  mode: standard\n  region: 1\n"
                        "  enabled: false\n")
    desired = prof.to_desired(snap, prof.load(p), ME)
    assert desired.beacon["should_share_location"] is False
    assert desired.beacon["aprs_callsign"] == "KD9ABC"
    assert desired.regions[0][29]["rx_freq"] == 144.39
    assert desired.active_region == snap.active_region  # not switched to the beacon channel
    assert prof.export(desired, ME, regions=[1])["aprs"]["enabled"] is False


def test_aprs_on_selects_the_beacon_channel(tmp_path, snap):
    from uvpro_kit.core import ops

    p = write(tmp_path, "uvpro_profile: 1\naprs:\n  mode: standard\n  region: 2\n"
                        "  enabled: false\n")
    off = prof.to_desired(snap, prof.load(p), ME)
    on = ops.set_sharing(True)(off.copy_deep())
    assert on.beacon["should_share_location"] is True
    assert (on.active_region, on.settings["channel_a"]) == (1, 29)
