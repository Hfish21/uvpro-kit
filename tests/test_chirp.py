from pathlib import Path

from benlink.protocol.command.rf_ch import DCS

from uvpro_kit.core import chirp
from uvpro_kit.core.channels import from_spec, to_channel, to_spec

SAMPLE = (Path(__file__).parent / "data" / "chirp-sample.csv").read_text()


def by_name(result):
    return {c.name: c for c in result.channels}


def test_import_maps_duplex_tones_and_modes():
    res = chirp.import_csv(SAMPLE)
    ch = by_name(res)
    assert ch["SIMPLEX"].tx == 146.52 and ch["SIMPLEX"].tx_tone is None
    assert ch["RPT MINUS"].tx == 146.16 and ch["RPT MINUS"].tx_tone == 100.0
    assert ch["RPT MINUS"].rx_tone is None
    assert ch["RPT PLUS"].tx == 447.1 and ch["RPT PLUS"].rx_tone == 123.0
    assert not ch["RPT PLUS"].scan and ch["RPT PLUS"].power == "low"
    assert ch["DCS RPT"].tx_tone == DCS(754) and ch["DCS RPT"].bandwidth == "narrow"
    assert ch["DCS RPT"].power == "high"
    assert ch["CROSS"].tx_tone == 103.5 and ch["CROSS"].rx_tone == DCS(131)
    assert ch["SPLIT"].tx == 446.0
    assert ch["RXONLY"].tx_disable


def test_import_skips_with_reasons():
    res = chirp.import_csv(SAMPLE)
    reasons = {s.name: s.reason for s in res.skipped}
    assert "DV" in reasons["DSTAR"]
    assert "inverted" in reasons["INVERTED"]
    assert "longer than 10" in reasons["A NAME TOO LONG"]
    assert [s.row for s in res.skipped] == [9, 10, 11]


def test_truncate_names():
    res = chirp.import_csv(SAMPLE, truncate_names=True)
    assert "A NAME TOO" in by_name(res)


def test_export_import_round_trip():
    first = chirp.import_csv(SAMPLE).channels
    again = chirp.import_csv(chirp.export_csv(first)).channels
    assert [c.view() for c in again] == [c.view() for c in first]


def test_spec_survives_benlink_dump():
    for spec in chirp.import_csv(SAMPLE).channels:
        dump = to_channel(from_spec(spec, 3)).model_dump(mode="json")
        assert to_spec(dump).view() == spec.view()


def test_export_power_is_watts():
    text = chirp.export_csv(chirp.import_csv(SAMPLE).channels)
    powers = {line.split(",")[15] for line in text.splitlines()[1:]}
    assert powers <= {"5.0W", "2.0W", "1.0W"}
