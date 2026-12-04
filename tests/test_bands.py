from uvpro_kit.core.bands import can_receive, can_transmit, parse_freq_range


def test_parse_documented_example():
    body = bytes.fromhex("406C 4088 8088 00AE 012C 0226 8190 0208 4000 0000".replace(" ", ""))
    bands = parse_freq_range(body)
    assert [(b.low_mhz, b.high_mhz, b.capability) for b in bands] == [
        (108, 136, "am_rx"), (136, 174, "fm_txrx"), (300, 550, "fm_rx"), (400, 520, "fm_txrx"),
    ]


def test_builtin_bands():
    assert can_transmit(146.52) and can_transmit(446.0)
    assert not can_transmit(162.4) and can_receive(162.4)
    assert not can_receive(900.0)
