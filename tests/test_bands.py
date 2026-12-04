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


def test_sanitize_channel_reply():
    from uvpro_kit.core.transport import sanitize_channel_reply

    head = bytes([0x00, 0x02, 0x80, 0x0D, 0x00])
    erased = bytes([0x0D]) + bytes(4) + b"\xff\xff" + bytes(18)
    cleaned = sanitize_channel_reply(head + erased)
    assert cleaned == head + bytes([0x0D]) + bytes(24)
    good = bytes.fromhex("1d089b3770089b377000000000500041505253000000000000")
    assert sanitize_channel_reply(head + good) == head + good
    bad_name = good[:15] + b"AP\xffRS" + bytes(5)
    assert sanitize_channel_reply(head + bad_name)[5 + 15 :].rstrip(b"\0") == b"APRS"

    padded_junk = good[:15] + bytes(8) + b"\xff\xff"
    assert sanitize_channel_reply(head + padded_junk)[5 + 15 :] == bytes(10)


def test_unparseable_channel_reads_as_empty():
    from benlink.protocol.command.message import Message

    import uvpro_kit.core.transport  # noqa: F401  (installs the tolerant parser)

    head = bytes([0x00, 0x02, 0x80, 0x0D, 0x00])
    junk = bytes([0x05]) + bytes(12) + bytes([0x04]) + bytes(11)  # padding bits set
    msg = Message.from_bytes(head + junk)
    assert msg.body.rf_ch.rx_freq == 0 and msg.body.rf_ch.channel_id == 5
