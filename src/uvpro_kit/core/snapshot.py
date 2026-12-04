"""A snapshot is the radio's whole programmable state. Backups are saved snapshots."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from .. import __version__
from . import store
from .errors import RadioError, UserError
from .radio import Radio

Progress = Callable[[str], None]


class Snapshot(BaseModel):
    kit_version: str = __version__
    taken_at: str = ""
    label: str = ""
    device_info: dict = {}
    active_region: int = 0
    region_names: list[str] = []
    regions: list[list[dict]] = []
    settings: dict = {}
    beacon: dict = {}
    aprs_path: str | None = None
    buttons: list[dict] | None = None

    def copy_deep(self) -> Snapshot:
        return Snapshot.model_validate(json.loads(self.model_dump_json()))


async def capture(radio: Radio, progress: Progress | None = None) -> Snapshot:
    say = progress or (lambda _m: None)
    info = await radio.device_info()
    start = await radio.active_region()
    regions: list[list[dict]] = []
    try:
        for r in range(info.region_count):
            say(f"Reading region {r + 1} of {info.region_count}")
            await radio.use_region(r)
            regions.append([c.model_dump(mode="json") for c in await radio.channels()])
    finally:
        await radio.use_region(start)
    say("Reading settings")
    snap = Snapshot(
        taken_at=store.now().isoformat(timespec="seconds"),
        device_info=info.model_dump(mode="json"),
        active_region=start,
        region_names=await radio.region_names(),
        regions=regions,
        settings=(await radio.settings()).model_dump(mode="json"),
        beacon=(await radio.beacon()).model_dump(mode="json"),
    )
    # These two use commands not yet exercised on every firmware; a failure leaves them out
    # of the snapshot rather than blocking the backup.
    try:
        snap.aprs_path = await radio.aprs_path()
    except RadioError:
        pass
    try:
        snap.buttons = [b.__dict__ for b in await radio.buttons()]
    except (RadioError, ValueError, KeyError):
        pass
    return snap


def save(snap: Snapshot, label: str) -> str:
    stamp = store.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label)[:40] or "backup"
    backup_id = f"{stamp}-{safe}"
    snap.label = label
    (store.backups_dir() / f"{backup_id}.json").write_text(snap.model_dump_json(indent=2))
    return backup_id


def path_of(backup_id: str) -> Path:
    direct = Path(backup_id).expanduser()
    if direct.suffix == ".json" and direct.exists():
        return direct
    candidate = store.backups_dir() / f"{backup_id.removesuffix('.json')}.json"
    if candidate.exists():
        return candidate
    matches = sorted(store.backups_dir().glob(f"{backup_id}*.json"))
    if len(matches) == 1:
        return matches[0]
    raise UserError(f"No backup called '{backup_id}'.", "See the list with: uvpro backup list")


def load(backup_id: str) -> Snapshot:
    return Snapshot.model_validate_json(path_of(backup_id).read_text())


def list_backups() -> list[dict]:
    out = []
    for p in sorted(store.backups_dir().glob("*.json")):
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        used = sum(1 for region in data.get("regions", []) for c in region if c.get("rx_freq"))
        out.append({
            "id": p.stem,
            "taken_at": data.get("taken_at", ""),
            "label": data.get("label", ""),
            "channels": used,
        })
    return out
