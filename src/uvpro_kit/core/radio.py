"""Every operation the kit performs on the radio, on top of one open `Link`."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass

from benlink.command import BeaconSettings, Channel, DeviceInfo, Position, Settings, Status
from benlink.protocol.command.pf import PF, GetPFReplyBody, PFActionType, PFEffectType

from .bands import Band, parse_freq_range
from .errors import RadioError
from .transport import Link

# Basic-group opcodes benlink has no message bodies for.
SET_VOLUME, GET_VOLUME = 23, 22
FM_GET_STATUS, FM_SET_MODE, FM_SEEK_UP, FM_SEEK_DOWN, FM_SET_FREQ = 24, 25, 26, 27, 28
READ_FREQ_RANGE = 39
GET_PF, SET_PF = 55, 56
# DO_PROG_FUNC (66) is refused by firmware 144 with INVALID_PARAMETER for every effect tried,
# so remote button presses are not offered.
WRITE_REGION_NAME, SET_REGION, READ_REGION_NAME = 59, 60, 73
SET_APRS_PATH, GET_APRS_PATH = 71, 72

NAME_LEN = 10


@dataclass
class FmStatus:
    on: bool
    seeking: bool
    mhz: float


@dataclass
class Button:
    button: int
    action: str
    effect: str


class Radio:
    def __init__(self, link: Link):
        self.link = link
        self._info: DeviceInfo | None = None

    # ---- identity and state -------------------------------------------------

    async def device_info(self) -> DeviceInfo:
        if self._info is None:
            self._info = await self.link.call(self.link.conn.get_device_info)
        return self._info

    async def status(self) -> Status:
        return await self.link.call(self.link.conn.get_status)

    async def battery_percent(self) -> int:
        return await self.link.call(self.link.conn.get_battery_level_as_percentage)

    async def battery_voltage(self) -> float:
        return await self.link.call(self.link.conn.get_battery_voltage)

    async def position(self) -> Position | None:
        try:
            return await self.link.call(self.link.conn.get_position)
        except RadioError:
            return None

    async def bands(self) -> list[Band]:
        body = await self.link.request_raw(READ_FREQ_RANGE, b"\x00")
        return parse_freq_range(body[1:])

    # ---- settings and beacon ------------------------------------------------

    async def settings(self) -> Settings:
        return await self.link.call(self.link.conn.get_settings)

    async def set_settings(self, settings: Settings) -> None:
        await self.link.call(self.link.conn.set_settings, settings)

    async def beacon(self) -> BeaconSettings:
        return await self.link.call(self.link.conn.get_beacon_settings)

    async def set_beacon(self, beacon: BeaconSettings) -> None:
        await self.link.call(self.link.conn.set_beacon_settings, beacon)

    async def aprs_path(self) -> str:
        body = await self.link.request_raw(GET_APRS_PATH)
        return body[1:].split(b"\x00")[0].decode("utf-8", "replace")

    async def set_aprs_path(self, path: str) -> None:
        await self.link.request_raw(SET_APRS_PATH, path.encode("utf-8"))

    # ---- regions and channels -----------------------------------------------

    async def active_region(self) -> int:
        return (await self.status()).curr_region

    async def use_region(self, region: int, timeout: float = 5.0) -> None:
        """Switch the active region (0-based) and wait until the radio reports it."""
        info = await self.device_info()
        if not 0 <= region < info.region_count:
            raise RadioError(f"Region {region + 1} doesn't exist (radio has {info.region_count}).")
        if await self.active_region() == region:
            return
        await self.link.send_raw(SET_REGION, bytes([region]))
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.3)
            if await self.active_region() == region:
                return
        raise RadioError(f"The radio didn't switch to region {region + 1}.")

    @asynccontextmanager
    async def in_region(self, region: int):
        """Switch to a region for the duration, then put the radio back where it was."""
        start = await self.active_region()
        try:
            await self.use_region(region)
            yield
        finally:
            await self.use_region(start)

    async def channels(self) -> list[Channel]:
        """All channel slots of the active region."""
        info = await self.device_info()
        return [await self.channel(i) for i in range(info.channel_count)]

    async def channel(self, slot: int) -> Channel:
        return await self.link.call(self.link.conn.get_channel, slot)

    async def set_channel(self, channel: Channel) -> None:
        await self.link.call(self.link.conn.set_channel, channel)

    async def region_name(self, region: int) -> str:
        body = await self.link.request_raw(READ_REGION_NAME, bytes([region]))
        return body[2:].split(b"\x00")[0].decode("utf-8", "replace").strip()

    async def region_names(self) -> list[str]:
        info = await self.device_info()
        return [await self.region_name(i) for i in range(info.region_count)]

    async def set_region_name(self, region: int, name: str) -> None:
        raw = name.encode("utf-8")[:NAME_LEN]
        await self.link.request_raw(WRITE_REGION_NAME, bytes([region]) + raw.ljust(NAME_LEN, b"\0"))

    # ---- audio and FM -------------------------------------------------------

    async def volume(self) -> int:
        body = await self.link.request_raw(GET_VOLUME)
        return body[1]

    async def set_volume(self, level: int) -> None:
        await self.link.request_raw(SET_VOLUME, bytes([level]))

    async def fm_status(self) -> FmStatus:
        body = await self.link.request_raw(FM_GET_STATUS)
        flags, freq = body[1], int.from_bytes(body[3:5], "big")
        return FmStatus(on=bool(flags & 0x80), seeking=bool(flags & 0x10), mhz=freq / 100)

    async def fm_power(self, on: bool) -> None:
        await self.link.request_raw(FM_SET_MODE, bytes([2 if on else 0]))

    async def fm_tune(self, mhz: float) -> None:
        # The radio ignores a tune while the receiver is off (verified), so switch it on first.
        if not (await self.fm_status()).on:
            await self.fm_power(True)
            await asyncio.sleep(0.5)
        await self.link.request_raw(FM_SET_FREQ, round(mhz * 100).to_bytes(2, "big"))

    async def fm_seek(self, up: bool, timeout: float = 15.0) -> FmStatus:
        """Seek to the next station. The radio sends no reply to a seek (verified), so send it
        and poll until it stops seeking."""
        await self.link.send_raw(FM_SEEK_UP if up else FM_SEEK_DOWN)
        deadline = asyncio.get_running_loop().time() + timeout
        await asyncio.sleep(1.0)
        st = await self.fm_status()
        while st.seeking and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.5)
            st = await self.fm_status()
        return st

    # ---- programmable buttons -----------------------------------------------

    async def buttons(self) -> list[Button]:
        body = await self.link.request_raw(GET_PF)
        reply = GetPFReplyBody.from_bytes(body)
        return [_button(pf) for pf in reply.pf]

    async def set_buttons(self, buttons: list[Button]) -> None:
        payload = bytes(PFEffectType[b.effect.upper()].value for b in buttons)
        await self.link.request_raw(SET_PF, payload)
        await asyncio.sleep(0.8)  # the radio commits PF writes asynchronously



def _button(pf: PF) -> Button:
    action = pf.action.name if isinstance(pf.action, PFActionType) else str(pf.action)
    effect = pf.effect.name if isinstance(pf.effect, PFEffectType) else str(pf.effect)
    return Button(pf.button_id, action.lower(), effect.lower())
