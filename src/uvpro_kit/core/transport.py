"""Bluetooth LE transport: find the radio, connect, send typed and raw commands.

Typed commands go through benlink's `CommandConnection`. Commands benlink has no body for
are sent as raw frames: `group (u16 BE) | command (u16 BE) | payload`. Their replies are
caught with benlink's private `_add_message_handler`; this module is the only place that
touches benlink internals.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from benlink.command import CommandConnection, UnknownProtocolMessage  # noqa: E402
from bleak import BleakScanner  # noqa: E402
from bleak.exc import (  # noqa: E402
    BleakBluetoothNotAvailableError,
    BleakDeviceNotFoundError,
    BleakError,
)

from .errors import RadioError  # noqa: E402

RADIO_NAME = "UV-PRO"
BASIC_GROUP = 2
REPLY_TIMEOUT = 10.0
T = TypeVar("T")


class _QuietStderr:
    """Drops the debug lines benlink prints for enum values it doesn't know."""

    _noise = ("Unknown value for ", "[DEBUG] Unknown protocol message")

    def __init__(self, inner):
        self._inner = inner

    def write(self, s: str) -> int:
        if s.startswith(self._noise):
            return len(s)
        return self._inner.write(s)

    def __getattr__(self, name):
        return getattr(self._inner, name)


if not isinstance(sys.stderr, _QuietStderr):
    sys.stderr = _QuietStderr(sys.stderr)


@dataclass
class FoundRadio:
    id: str
    name: str
    rssi: int


async def scan(timeout: float = 15.0, settle: float = 2.0) -> list[FoundRadio]:
    """Find UV-PROs. The radio advertises intermittently, so keep listening up to `timeout`,
    stopping `settle` seconds after the first one appears (to catch any others nearby)."""
    radios: dict[str, FoundRadio] = {}
    first = asyncio.Event()

    def seen(dev, adv) -> None:
        name = dev.name or adv.local_name or ""
        if RADIO_NAME in name:
            radios[dev.address] = FoundRadio(dev.address, name, adv.rssi)
            first.set()

    try:
        async with BleakScanner(detection_callback=seen):
            try:
                await asyncio.wait_for(first.wait(), timeout=timeout)
                await asyncio.sleep(settle)
            except TimeoutError:
                pass
    except BleakBluetoothNotAvailableError as e:
        raise _bluetooth_off() from e
    return sorted(radios.values(), key=lambda r: -r.rssi)


def _bluetooth_off() -> RadioError:
    return RadioError("Bluetooth is off on this Mac.", "Turn it on from the menu bar, then retry.")


def _not_found() -> RadioError:
    return RadioError(
        "Can't find the radio.",
        "Check it's switched on, within a few metres, and not connected to the BTECH phone app.",
    )


def _not_paired() -> RadioError:
    return RadioError(
        "The radio dropped the connection while setting up.",
        "Pair it in System Settings > Bluetooth first. Run `uvpro pair` for step-by-step help.",
    )


def _needs_le_bond() -> RadioError:
    return RadioError(
        "The radio needs one more pairing step before it accepts commands.",
        "Put the radio in pairing mode, then run the command again. Run `uvpro pair` for help.",
    )


def translate(exc: BaseException) -> RadioError:
    """Turn a bleak/benlink failure into a RadioError with a plain cause and fix."""
    if isinstance(exc, RadioError):
        return exc
    if isinstance(exc, BleakBluetoothNotAvailableError):
        return _bluetooth_off()
    if isinstance(exc, BleakDeviceNotFoundError):
        return _not_found()
    text = str(exc)
    if "Insufficient Encryption" in text or "Insufficient Authentication" in text:
        return _needs_le_bond()
    if isinstance(exc, BleakError) and "disconnected" in text.lower():
        return _not_paired()
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return RadioError("The radio stopped answering.", "Move closer and try again.")
    if isinstance(exc, ValueError) and "failed:" in text:
        return RadioError(f"The radio refused the command ({text}).")
    return RadioError(f"Bluetooth error: {text or type(exc).__name__}")


class Link:
    """One open connection to the radio. Use as `async with Link(radio_id) as link:`."""

    def __init__(self, radio_id: str):
        self.radio_id = radio_id
        self.conn = CommandConnection.new_ble(radio_id)

    async def __aenter__(self) -> Link:
        try:
            await asyncio.wait_for(self.conn.connect(), timeout=30)
        except BaseException as e:
            raise translate(e) from e
        return self

    async def __aexit__(self, *exc) -> None:
        try:
            await self.conn.disconnect()
        except Exception:
            pass

    async def call(
        self, fn: Callable[..., Awaitable[T]], *args, timeout: float = REPLY_TIMEOUT
    ) -> T:
        """Run a typed benlink call with a timeout and translated errors."""
        try:
            return await asyncio.wait_for(fn(*args), timeout=timeout)
        except BaseException as e:
            raise translate(e) from e

    async def send_raw(self, command: int, payload: bytes = b"") -> None:
        frame = BASIC_GROUP.to_bytes(2, "big") + command.to_bytes(2, "big") + payload
        try:
            await self.conn.send_bytes(frame)
        except BaseException as e:
            raise translate(e) from e

    async def request_raw(
        self, command: int, payload: bytes = b"", timeout: float = REPLY_TIMEOUT
    ) -> bytes:
        """Send a raw command and return its reply body (starting with the status byte)."""
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bytes] = loop.create_future()

        def handler(msg) -> None:
            if not isinstance(msg, UnknownProtocolMessage) or fut.done():
                return
            m = msg.message
            if not m.is_reply or int(m.command) != command:
                return
            body = m.body if isinstance(m.body, (bytes, bytearray)) else m.body.to_bytes()
            fut.set_result(bytes(body))

        remove = self.conn._add_message_handler(handler)
        try:
            await self.send_raw(command, payload)
            body = await asyncio.wait_for(fut, timeout=timeout)
        except RadioError:
            raise
        except BaseException as e:
            raise translate(e) from e
        finally:
            remove()
        if body and body[0] != 0:
            raise RadioError(f"The radio refused command {command} (status {body[0]}).")
        return body

    def on_event(self, handler: Callable) -> Callable[[], None]:
        return self.conn.add_event_handler(handler)
