from uvpro_kit.core.changes import KIND_ORDER, diff
from uvpro_kit.core.channels import ChannelSpec, from_spec


def test_identical_is_empty(snap):
    assert diff(snap, snap.copy_deep()) == []


def test_channel_and_settings_changes(snap):
    want = snap.copy_deep()
    want.regions[2][4] = from_spec(ChannelSpec("TRAIL 1", 146.52, 146.52), 4)
    want.settings["squelch_level"] = 3
    want.region_names[2] = "MOAB"
    changes = sorted(diff(snap, want), key=lambda c: KIND_ORDER.index(c.kind))
    assert [c.kind for c in changes] == ["region_name", "channel", "settings"]
    assert changes[1].describe() == "Region 3 slot 5: add TRAIL 1 146.5200"
    assert changes[2].describe() == "Setting squelch_level: 1 -> 3"


def test_float_noise_is_not_a_change(snap):
    want = snap.copy_deep()
    want.regions[0][0]["rx_freq"] = 144.6250000001
    assert diff(snap, want) == []
