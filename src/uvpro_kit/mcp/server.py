"""MCP server: the CLI's capabilities as tools for Claude and other MCP clients.

Run with `uvpro mcp` (stdio). Every tool calls `core/`; nothing here talks to the radio
directly. Tools that change stored configuration preview by default and write only when called
with `confirm=true`. Live controls (volume, FM, switching region) act immediately, as in the CLI.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from functools import wraps
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from .. import __version__
from ..core import aprs as aprs_mod
from ..core import chirp, ops, settings_catalog, snapshot, store
from ..core import profile as prof
from ..core.bands import BUILTIN_BANDS
from ..core.changes import write_session
from ..core.channels import to_spec
from ..core.errors import KitError, UserError
from ..core.radio import Radio
from ..core.snapshot import Snapshot
from ..core.transport import Link, scan

INSTRUCTIONS = """\
Controls a BTECH UV-PRO ham radio over Bluetooth on this Mac.

Rules:
- Tools that change the radio's configuration take `confirm`. Call them first without it: you
  get the exact list of changes and nothing is written. Show that list to the user and call
  again with confirm=true only after they agree. A backup is taken before every write.
- Regions are numbered 1-6 and channel slots 1-30, as on the radio's screen.
- Reading the whole radio takes 20-45 seconds, so writes are slow; tell the user.
- Only one Bluetooth connection at a time: if the radio isn't found, the BTECH phone app may be
  connected to it.
- Transmitting needs an amateur licence. Standard APRS mode makes the user's position public on
  aprs.fi.
- To write a shareable profile, read the `uvpro://reference/profiles` and
  `uvpro://reference/example-profile` resources, then call validate_profile before apply_profile.
"""

mcp = FastMCP("uvpro", instructions=INSTRUCTIONS, version=__version__)

READ = {"readOnlyHint": True, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
         "openWorldHint": False}
LIVE = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

_radio_lock = asyncio.Lock()
# A preview's snapshot is reused by the confirming call if it comes soon after, so a confirmed
# write doesn't have to read the whole radio a second time.
CACHE_SECONDS = 180
_cache: dict[str, tuple[float, Snapshot]] = {}


def _tool_error(e: KitError) -> ToolError:
    return ToolError(e.message + (f" {e.hint}" if e.hint else ""))


def _safe(fn: Callable[..., Awaitable[Any]]):
    @wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except KitError as e:
            raise _tool_error(e) from e

    return wrapper


@asynccontextmanager
async def _radio():
    async with _radio_lock:
        async with Link(store.require_radio_id()) as link:
            yield Radio(link)


async def _read(fn: Callable[[Radio], Awaitable[Any]]) -> Any:
    async with _radio() as r:
        return await fn(r)


async def _write(
    build: ops.Build | Callable[[Radio], Awaitable[ops.Build]],
    *,
    command: str,
    label: str,
    confirm: bool,
    needs_radio: bool = False,
) -> dict:
    radio_id = store.require_radio_id()
    async with _radio() as r:
        b = await build(r) if needs_radio else build  # type: ignore[operator]
        cached = _cache.get(radio_id)
        current = cached[1] if confirm and cached and time.time() - cached[0] < CACHE_SECONDS \
            else None
        if current is None:
            current = await snapshot.capture(r)
        result = await write_session(
            r, b, command=f"{command} (mcp)", label=label, confirm=lambda _c: True,
            dry_run=not confirm, current=current.copy_deep(),
        )
    if confirm:
        _cache.pop(radio_id, None)
    else:
        _cache[radio_id] = (time.time(), current)
    data = result.to_dict()
    if not confirm and result.changes:
        data["note"] = ("Nothing written yet. Show these changes to the user; call again with "
                        "confirm=true if they agree.")
    elif not result.changes:
        data["note"] = "No changes needed; the radio already matches."
    return data


def _text_or_file(text: str | None, path: str | None, what: str) -> str:
    if text:
        return text
    if path:
        p = Path(path).expanduser()
        if not p.exists():
            raise UserError(f"No such file: {p}")
        return p.read_text()
    raise UserError(f"Give the {what} as text or a file path.")


# ---- setup and status ---------------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def find_radios() -> list[dict]:
    """List UV-PRO radios Bluetooth can see right now (takes up to 15 seconds)."""
    return [r.__dict__ for r in await scan()]


@mcp.tool(annotations=READ)
@_safe
async def radio_status() -> dict:
    """Model, firmware, battery, active region and channel, GPS lock, TX/RX state, bands."""
    return await _read(ops.status)


@mcp.tool(annotations=READ)
@_safe
async def get_identity() -> dict:
    """The user's callsign, APRS SSID and symbol stored on this Mac, and the chosen radio."""
    cfg = store.load_config()
    return {"identity": cfg.identity.model_dump() if cfg.identity else None,
            "radio": cfg.radio.model_dump() if cfg.radio else None}


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
@_safe
async def set_identity(callsign: str | None = None, ssid: int | None = None,
                       symbol: str | None = None) -> dict:
    """Change the callsign, APRS SSID (0-15) or two-character APRS symbol stored on this Mac.
    Doesn't touch the radio."""
    cfg = store.load_config()
    base = cfg.identity.model_dump() if cfg.identity else {}
    updates = {k: v for k, v in {"callsign": callsign, "ssid": ssid, "symbol": symbol}.items()
               if v is not None}
    try:
        cfg.identity = store.Identity(**{**base, **updates})
    except ValueError as e:
        raise UserError(str(e)) from None
    store.save_config(cfg)
    return cfg.identity.model_dump()


# ---- backups and log ----------------------------------------------------------------------

@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False})
@_safe
async def create_backup(label: str = "manual") -> dict:
    """Save a complete copy of the radio's setup on this Mac (20-45 seconds)."""
    snap = await _read(snapshot.capture)
    backup_id = snapshot.save(snap, label)
    return {"id": backup_id, "path": str(snapshot.path_of(backup_id))}


@mcp.tool(annotations=READ)
@_safe
async def list_backups() -> list[dict]:
    """Saved backups, oldest first."""
    return snapshot.list_backups()


@mcp.tool(annotations=READ)
@_safe
async def show_backup(backup_id: str) -> dict:
    """What a backup contains: region names and the channels in each region."""
    snap = snapshot.load(backup_id)
    return {
        "id": backup_id, "taken_at": snap.taken_at, "active_region": snap.active_region + 1,
        "regions": [{"region": i + 1, "name": snap.region_names[i],
                     "channels": ops.channel_rows(slots)} for i, slots in enumerate(snap.regions)],
    }


@mcp.tool(annotations=WRITE)
@_safe
async def restore_backup(backup_id: str, confirm: bool = False) -> dict:
    """Put the radio back exactly as a backup recorded it."""
    target = snapshot.load(backup_id)
    return await _write(ops.restore(target), command=f"backup restore {backup_id}",
                        label="restore", confirm=confirm)


@mcp.tool(annotations=READ)
@_safe
async def write_log(limit: int = 20) -> list[dict]:
    """Recent writes to the radio, each with the backup taken before it."""
    return store.read_log(limit)


# ---- channels and regions -----------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def list_channels(region: int | None = None, include_empty: bool = False) -> dict:
    """Channels in a region (1-6, default: the active one)."""
    r, dumps = await _read(lambda rd: ops.read_region(rd, region))
    return {"region": r + 1, "channels": ops.channel_rows(dumps, include_empty)}


@mcp.tool(annotations=WRITE)
@_safe
async def set_channel(
    slot: int,
    region: int | None = None,
    name: str | None = None,
    rx: float | None = None,
    tx: float | None = None,
    offset: float | None = None,
    tone: str | None = None,
    rx_tone: str | None = None,
    power: str | None = None,
    bandwidth: str | None = None,
    mode: str | None = None,
    scan: bool | None = None,
    confirm: bool = False,
) -> dict:
    """Create or edit one channel. Omitted fields keep their value. rx/tx/offset in MHz
    (offset e.g. -0.6); tone/rx_tone as CTCSS "100.0", DCS "D023" or "none"; power
    high|medium|low; bandwidth wide|narrow; mode fm|am; name up to 10 characters."""
    build = ops.set_channel(slot, region, name=name, rx=rx, tx=tx, offset=offset, tone=tone,
                            rx_tone=rx_tone, power=power, bandwidth=bandwidth, mode=mode,
                            scan=scan)
    return await _write(build, command=f"channels set {slot}", label=f"set-slot-{slot}",
                        confirm=confirm)


@mcp.tool(annotations=WRITE)
@_safe
async def clear_channel(slot: int, region: int | None = None, confirm: bool = False) -> dict:
    """Empty one channel slot."""
    return await _write(ops.clear_channel(slot, region), command=f"channels clear {slot}",
                        label=f"clear-slot-{slot}", confirm=confirm)


@mcp.tool(annotations=WRITE)
@_safe
async def import_channels_csv(csv_text: str | None = None, path: str | None = None,
                              region: int | None = None, truncate_names: bool = False,
                              confirm: bool = False) -> dict:
    """Load a CHIRP CSV (as text or a file path) into a region, replacing it. Rows the radio
    can't use are listed under `skipped`."""
    result = chirp.import_csv(_text_or_file(csv_text, path, "CSV"), truncate_names)
    if not result.channels:
        raise UserError("No usable channels in that CSV.")
    data = await _write(ops.replace_region(result.channels, region), command="channels import",
                        label="import", confirm=confirm)
    data["skipped"] = [s.__dict__ for s in result.skipped]
    return data


@mcp.tool(annotations=READ)
@_safe
async def export_channels_csv(region: int | None = None) -> dict:
    """A region as CHIRP CSV text."""
    r, dumps = await _read(lambda rd: ops.read_region(rd, region))
    return {"region": r + 1, "csv": chirp.export_csv([to_spec(d) for d in dumps])}


@mcp.tool(annotations=READ)
@_safe
async def list_regions() -> list[dict]:
    """The six regions with their names; `active` marks the one in use."""
    async def go(rd: Radio):
        return await rd.region_names(), await rd.active_region()

    names, active = await _read(go)
    return [{"region": i + 1, "name": n, "active": i == active} for i, n in enumerate(names)]


@mcp.tool(annotations=LIVE)
@_safe
async def use_region(region: int) -> dict:
    """Switch the radio to another region (1-6). Acts immediately."""
    r = ops.region_index(region, 0)
    before = await _read(lambda rd: _switch(rd, r))
    store.append_log(f"region use {region} (mcp)", None, "ok",
                     [f"Active region: {before + 1} -> {region}"])
    return {"active_region": region}


async def _switch(rd: Radio, r: int) -> int:
    before = await rd.active_region()
    await rd.use_region(r)
    return before


@mcp.tool(annotations=WRITE)
@_safe
async def rename_region(region: int, name: str, confirm: bool = False) -> dict:
    """Name a region (up to 10 characters), shown on the radio's screen."""
    return await _write(ops.rename_region(region, name), command=f"region rename {region}",
                        label=f"rename-region-{region}", confirm=confirm)


# ---- profiles -----------------------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def export_profile(regions: list[int] | None = None, name: str = "") -> dict:
    """The radio's setup as shareable profile YAML. The user's callsign becomes {callsign}.
    `regions` (1-6) limits it; default is every region in use."""
    snap = await _read(snapshot.capture)
    data = prof.export(snap, store.load_config().identity, regions, name)
    return {"profile_yaml": prof.dump_yaml(data)}


@mcp.tool(annotations=READ)
@_safe
async def validate_profile(profile_yaml: str | None = None, path: str | None = None) -> dict:
    """Check a profile (YAML text or file path) without the radio. Lists every problem."""
    p = prof.loads(_text_or_file(profile_yaml, path, "profile"))
    problems = prof.problems(p, store.load_config().identity, BUILTIN_BANDS)
    return {"valid": not problems, "problems": problems,
            "regions": [r.region for r in p.regions], "settings": len(p.settings),
            "aprs": p.aprs.mode if p.aprs else None}


@mcp.tool(annotations=WRITE)
@_safe
async def apply_profile(profile_yaml: str | None = None, path: str | None = None,
                        confirm: bool = False) -> dict:
    """Program the radio from a profile (YAML text or file path). Regions it lists are replaced
    whole; others are left alone. Fills in the user's callsign from their setup."""
    p = prof.loads(_text_or_file(profile_yaml, path, "profile"))
    identity = store.load_config().identity

    async def prepare(rd: Radio) -> ops.Build:
        try:
            bands = await rd.bands() or BUILTIN_BANDS
        except Exception:
            bands = BUILTIN_BANDS
        return ops.apply_profile(p, identity, bands)

    return await _write(prepare, command="profile apply", label="apply-profile",
                        confirm=confirm, needs_radio=True)


@mcp.tool(annotations=READ)
@_safe
async def profile_format() -> dict:
    """The profile file format reference and a complete example, for writing a profile."""
    return {"reference_markdown": prof.reference_doc(), "example_yaml": prof.example_text()}


@mcp.resource("uvpro://reference/profiles", mime_type="text/markdown")
def profile_reference() -> str:
    """The profile file format."""
    return prof.reference_doc()


@mcp.resource("uvpro://reference/example-profile", mime_type="application/yaml")
def example_profile() -> str:
    """A complete example profile."""
    return prof.example_text()


# ---- settings -----------------------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def list_settings() -> list[dict]:
    """Every radio setting with its current value, allowed values and description."""
    values = (await _read(lambda rd: rd.settings())).model_dump(mode="json")
    return [{"name": n, "value": values.get(n), "allowed": i.allowed(),
             "description": i.description} for n, i in settings_catalog.CATALOG.items()]


@mcp.tool(annotations=READ)
@_safe
async def get_setting(name: str) -> dict:
    """One radio setting by name (see list_settings)."""
    info = settings_catalog.info(name)
    value = (await _read(lambda rd: rd.settings())).model_dump(mode="json").get(name)
    return {"name": name, "value": value, "allowed": info.allowed()}


@mcp.tool(annotations=WRITE)
@_safe
async def set_settings(updates: dict[str, str | int | bool], confirm: bool = False) -> dict:
    """Change settings, e.g. {"squelch_level": 3, "vox_en": "off"}."""
    return await _write(ops.set_settings(updates), command="settings set", label="settings",
                        confirm=confirm)


# ---- APRS ---------------------------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def aprs_status() -> dict:
    """How position sharing is set up: on/off, format, identity, interval, path, beacon
    channel."""
    snap = await _read(snapshot.capture)
    return aprs_mod.describe(snap)


@mcp.tool(annotations=WRITE)
@_safe
async def aprs_setup(mode: str, freq: float | None = None, region: int | None = None,
                     slot: int = 30, interval: int = aprs_mod.DEFAULT_INTERVAL,
                     message: str = "", path: str | None = None, sharing: bool = True,
                     confirm: bool = False) -> dict:
    """Set up position beaconing. mode: standard (144.390, public on aprs.fi), private (a
    simplex freq, radio-to-radio) or bss (Benshi radios only). Puts the beacon channel in
    region/slot and selects it. interval in seconds (multiple of 10). message up to 18
    characters; {callsign} allowed. sharing=false sets it all up without beaconing yet."""
    identity = store.require_identity()
    build = ops.aprs_setup(identity, mode=mode, freq=freq, region=region, slot=slot,
                           interval=interval, message=message, path=path, enabled=sharing)
    return await _write(build, command=f"aprs setup --mode {mode}", label=f"aprs-{mode}",
                        confirm=confirm)


@mcp.tool(annotations=WRITE)
@_safe
async def set_position_sharing(on: bool, confirm: bool = False) -> dict:
    """Turn position beaconing on or off, keeping the rest of the APRS setup."""
    word = "on" if on else "off"
    return await _write(ops.set_sharing(on), command=f"aprs {word}", label=f"aprs-{word}",
                        confirm=confirm)


@mcp.tool(annotations=WRITE)
@_safe
async def aprs_path(path: str | None = None, confirm: bool = False) -> dict:
    """Show the APRS digipeater path, or set it (e.g. "WIDE1-1,WIDE2-1"; "" for none)."""
    if path is None:
        return {"path": await _read(lambda rd: rd.aprs_path())}
    return await _write(ops.set_aprs_path(path), command="aprs path", label="aprs-path",
                        confirm=confirm)


@mcp.tool(annotations=READ)
@_safe
async def gps_position() -> dict:
    """The radio's GPS position, or fix=false."""
    pos = await _read(lambda rd: rd.position())
    return {"fix": True, **pos.model_dump(mode="json")} if pos else {"fix": False}


# ---- live controls ------------------------------------------------------------------------

@mcp.tool(annotations=LIVE)
@_safe
async def volume(level: int | None = None) -> dict:
    """Show the speaker volume, or set it (0-15). Acts immediately."""
    if level is not None and not 0 <= level <= 15:
        raise UserError("Volume is 0-15.")

    async def go(rd: Radio) -> int:
        if level is not None:
            await rd.set_volume(level)
        return await rd.volume()

    now = await _read(go)
    if level is not None:
        store.append_log(f"volume {level} (mcp)", None, "ok", [f"Volume -> {now}"])
    return {"volume": now}


@mcp.tool(annotations=LIVE)
@_safe
async def fm(action: str = "status", mhz: float | None = None) -> dict:
    """FM broadcast receiver. action: status, on, off, tune (needs mhz, 76-108), seek_up,
    seek_down. Acts immediately."""
    actions: dict[str, Callable[[Radio], Awaitable[Any]] | None] = {
        "status": None,
        "on": lambda rd: rd.fm_power(True),
        "off": lambda rd: rd.fm_power(False),
        "tune": lambda rd: rd.fm_tune(mhz),  # type: ignore[arg-type]
        "seek_up": lambda rd: rd.fm_seek(True),
        "seek_down": lambda rd: rd.fm_seek(False),
    }
    if action not in actions:
        raise UserError(f"Unknown FM action '{action}'. Use: {', '.join(actions)}.")
    if action == "tune" and (mhz is None or not 76 <= mhz <= 108):
        raise UserError("tune needs mhz between 76 and 108.")

    async def go(rd: Radio):
        if fn := actions[action]:
            await fn(rd)
            await asyncio.sleep(0.5)
        return await rd.fm_status()

    st = await _read(go)
    if action != "status":
        store.append_log(f"fm {action} (mcp)", None, "ok", [f"fm {action}"])
    return st.__dict__


# ---- buttons ------------------------------------------------------------------------------

@mcp.tool(annotations=READ)
@_safe
async def list_buttons() -> dict:
    """What each button press does, and the functions that can be assigned."""
    items = await _read(lambda rd: rd.buttons())
    return {"buttons": [b.__dict__ for b in items], "functions": ops.EFFECTS}


@mcp.tool(annotations=WRITE)
@_safe
async def set_button(button: int, action: str, effect: str, confirm: bool = False) -> dict:
    """Change what a button press does (button and action as listed by list_buttons)."""
    return await _write(ops.set_button(button, action, effect),
                        command=f"buttons set {button} {action} {effect}", label="buttons",
                        confirm=confirm)


def run() -> None:
    mcp.run(show_banner=False)
