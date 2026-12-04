import pytest

from uvpro_kit.core import store
from uvpro_kit.core.errors import UserError


def test_identity_rules():
    i = store.Identity(callsign=" kd9abc ")
    assert i.callsign == "KD9ABC" and i.ssid == 7 and i.full == "KD9ABC-7"
    with pytest.raises(ValueError):
        store.Identity(callsign="TOOLONG1")
    with pytest.raises(ValueError):
        store.Identity(callsign="KD9ABC", symbol="/")


def test_config_round_trip():
    cfg = store.Config(identity=store.Identity(callsign="KD9ABC"), radio=store.RadioRef(id="X"))
    store.save_config(cfg)
    assert store.load_config() == cfg
    assert store.require_radio_id() == "X"


def test_missing_setup():
    with pytest.raises(UserError):
        store.require_identity()


def test_log(tmp_path):
    store.append_log("cmd", "b1", "ok", ["a", "b"])
    store.append_log("cmd2", None, "partial", [])
    entries = store.read_log()
    assert [e["command"] for e in entries] == ["cmd", "cmd2"]
    assert entries[0]["changes"] == 2
    assert store.read_log(1)[0]["command"] == "cmd2"
