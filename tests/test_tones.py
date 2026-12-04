import pytest
from benlink.protocol.command.rf_ch import DCS

from uvpro_kit.core.errors import UserError
from uvpro_kit.core.tones import format_offset, format_tone, parse_choice, parse_tone


@pytest.mark.parametrize("raw,expected", [
    (None, None), ("none", None), ("", None), (100, 100.0), ("88.5", 88.5),
    ("D023", DCS(23)), ("d754n", DCS(754)), ("D23", DCS(23)),
])
def test_parse_tone(raw, expected):
    assert parse_tone(raw) == expected


@pytest.mark.parametrize("raw", ["D023I", "D089", "50", "300", "abc"])
def test_parse_tone_rejects(raw):
    with pytest.raises(UserError):
        parse_tone(raw)


def test_format_tone_round_trip():
    for t in ["100.0", "D023", "none"]:
        assert format_tone(parse_tone(t)) == t


def test_choice_prefix():
    assert parse_choice("h", ("high", "medium", "low"), "power") == "high"
    with pytest.raises(UserError):
        parse_choice("x", ("high", "medium", "low"), "power")


def test_offset():
    assert format_offset(146.76, 146.16) == "-0.6"
    assert format_offset(146.52, 146.52) == ""
