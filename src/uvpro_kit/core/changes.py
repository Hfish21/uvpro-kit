"""The change engine. Every write in the kit goes through `write_session`:

1. Snapshot the radio.
2. Build the desired state.
3. Diff.
4. Preview and confirm.
5. Back up.
6. Write only what differs.
7. Verify by read-back.
8. Log.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from benlink.command import BeaconSettings, Settings

from . import aprs as aprs_mod
from . import snapshot as snap_mod
from . import store
from .channels import is_empty, normalise, to_channel, to_spec
from .errors import KitError, PartialWriteError, RadioError, UserError
from .radio import Button, Radio
from .snapshot import Snapshot
from .tones import format_offset, format_tone

# The active region is switched before settings are written: switching region resets the
# selected channel (`channel_a`), verified on firmware 144.
KIND_ORDER = ("region_name", "channel", "active", "settings", "beacon", "aprs_path", "buttons")


@dataclass
class Change:
    kind: str
    old: object
    new: object
    region: int | None = None
    slot: int | None = None
    field: str | None = None
    note: str | None = None

    def describe(self) -> str:
        text = self._describe()
        return f"{text} ({self.note})" if self.note else text

    def _describe(self) -> str:
        if self.kind == "channel":
            where = f"Region {self.region + 1} slot {self.slot + 1}"
            return f"{where}: {_channel_diff(self.old, self.new)}"
        if self.kind == "region_name":
            return f"Region {self.region + 1} name: {self.old!r} -> {self.new!r}"
        if self.kind in ("settings", "beacon"):
            label = "Setting" if self.kind == "settings" else "Beacon"
            return f"{label} {self.field}: {self.old!r} -> {self.new!r}"
        if self.kind == "aprs_path":
            return f"APRS path: {self.old!r} -> {self.new!r}"
        if self.kind == "buttons":
            before = {(b["button"], b["action"]): b["effect"] for b in self.old or []}
            moved = [f"button {b['button']} {b['action']}: {before.get((b['button'], b['action']))}"
                     f" -> {b['effect']}" for b in self.new
                     if before.get((b["button"], b["action"])) != b["effect"]]
            return "Buttons: " + ("; ".join(moved) or "reordered")
        if self.kind == "active":
            return f"Active region: {self.old + 1} -> {self.new + 1}"
        return f"{self.kind}: {self.old!r} -> {self.new!r}"

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "region": None if self.region is None else self.region + 1,
            "slot": None if self.slot is None else self.slot + 1, "field": self.field,
            "description": self.describe(),
        }


def _summary(dump: dict) -> str:
    spec = to_spec(dump)
    if spec is None:
        return "empty"
    parts = [spec.name or "(no name)", f"{spec.rx:.4f}"]
    if off := format_offset(spec.rx, spec.tx):
        parts.append(off)
    if spec.tx_tone is not None:
        parts.append(f"tone {format_tone(spec.tx_tone)}")
    return " ".join(parts)


def _channel_diff(old: dict, new: dict) -> str:
    if is_empty(old) and is_empty(new):
        return "reset empty slot"
    if is_empty(old):
        return f"add {_summary(new)}"
    if is_empty(new):
        return f"clear (was {_summary(old)})"
    a, b = to_spec(old).view(), to_spec(new).view()
    fields = [f"{k} {a[k]} -> {b[k]}" for k in a if a[k] != b[k]]
    return f"{b['name'] or '(no name)'}: " + (", ".join(fields) or "flags changed")


def _norm_channel(dump: dict, slot: int) -> dict:
    d = normalise({**dump, "channel_id": slot})
    d.pop("channel_id", None)
    return d


def reconcile(current: Snapshot, desired: Snapshot) -> None:
    """Apply the radio's path/region-3 memory overlap (see `aprs.path_spill`) to `desired`."""
    path = desired.aprs_path if desired.aprs_path is not None else current.aprs_path
    spill = aprs_mod.path_spill(path)
    if spill is None:
        return
    want = desired.region_names[aprs_mod.SHARED_REGION]
    if want not in ("", spill, current.region_names[aprs_mod.SHARED_REGION]):
        raise UserError(
            "Region 3 can't have a name while the APRS path is longer than 10 characters: "
            "the radio keeps the end of the path in region 3's name.", aprs_mod.REGION3_HINT)
    desired.region_names[aprs_mod.SHARED_REGION] = spill


def diff(current: Snapshot, desired: Snapshot) -> list[Change]:
    out: list[Change] = []
    for r, (old, new) in enumerate(zip(current.region_names, desired.region_names, strict=True)):
        if old != new:
            out.append(Change("region_name", old, new, region=r))
    pairs = zip(current.regions, desired.regions, strict=True)
    for r, (old_region, new_region) in enumerate(pairs):
        for s, (old, new) in enumerate(zip(old_region, new_region, strict=True)):
            if _norm_channel(old, s) != _norm_channel(new, s):
                out.append(Change("channel", old, new, region=r, slot=s))
    for kind in ("settings", "beacon"):
        old_d, new_d = getattr(current, kind), getattr(desired, kind)
        for key in new_d:
            if old_d.get(key) != new_d[key]:
                out.append(Change(kind, old_d.get(key), new_d[key], field=key))
    if desired.aprs_path is not None and desired.aprs_path != current.aprs_path:
        out.append(Change("aprs_path", current.aprs_path, desired.aprs_path))
    if desired.buttons is not None and desired.buttons != current.buttons:
        out.append(Change("buttons", current.buttons, desired.buttons))
    if desired.active_region != current.active_region:
        out.append(Change("active", current.active_region, desired.active_region))
    return out


WRITE_ATTEMPTS = 3


async def _write_channel(radio: Radio, c: Change) -> None:
    """Write one channel and read it straight back, retrying if it didn't stick. Firmware 144
    sometimes drops or corrupts writes to the region it's showing (seen 2026-12-04)."""
    want = _norm_channel(c.new, c.slot)
    for attempt in range(WRITE_ATTEMPTS):
        await radio.set_channel(to_channel({**c.new, "channel_id": c.slot}))
        got = (await radio.channel(c.slot)).model_dump(mode="json")
        if _norm_channel(got, c.slot) == want:
            return
        await asyncio.sleep(0.5 * (attempt + 1))
    # Leave it to verify() to report; carry on with the other channels.


async def apply(radio: Radio, desired: Snapshot, changes: list[Change], done: list[str]) -> None:
    """Write `changes` to the radio, appending each completed description to `done`."""
    for c in (c for c in changes if c.kind == "region_name"):
        await radio.set_region_name(c.region, c.new)
        done.append(c.describe())

    by_region: dict[int, list[Change]] = {}
    for c in (c for c in changes if c.kind == "channel"):
        by_region.setdefault(c.region, []).append(c)
    if by_region:
        async with radio.in_region(next(iter(by_region))):
            for region, items in by_region.items():
                await radio.use_region(region)
                for c in items:
                    await _write_channel(radio, c)
                    done.append(c.describe())

    for c in (c for c in changes if c.kind == "active"):
        await radio.use_region(c.new)
        done.append(c.describe())
    if any(c.kind == "settings" for c in changes):
        await radio.set_settings(Settings.model_validate(desired.settings))
        done.extend(c.describe() for c in changes if c.kind == "settings")
    if any(c.kind == "beacon" for c in changes):
        await radio.set_beacon(BeaconSettings.model_validate(desired.beacon))
        done.extend(c.describe() for c in changes if c.kind == "beacon")
    for c in (c for c in changes if c.kind == "aprs_path"):
        await radio.set_aprs_path(c.new)
        done.append(c.describe())
    for c in (c for c in changes if c.kind == "buttons"):
        await radio.set_buttons([Button(**b) for b in c.new])
        done.append(c.describe())


async def verify(radio: Radio, desired: Snapshot, changes: list[Change]) -> list[str]:
    """Read back what was written. Returns descriptions of anything that doesn't match."""
    problems: list[str] = []
    regions = sorted({c.region for c in changes if c.kind == "channel"})
    if regions:
        start = await radio.active_region()
        try:
            for r in regions:
                await radio.use_region(r)
                for c in (c for c in changes if c.kind == "channel" and c.region == r):
                    got = (await radio.channel(c.slot)).model_dump(mode="json")
                    if _norm_channel(got, c.slot) != _norm_channel(c.new, c.slot):
                        problems.append(f"Region {r + 1} slot {c.slot + 1} reads back differently")
        finally:
            await radio.use_region(start)
    if any(c.kind == "settings" for c in changes):
        got = (await radio.settings()).model_dump(mode="json")
        problems += [f"Setting {c.field} reads back as {got.get(c.field)!r}"
                     for c in changes if c.kind == "settings" and got.get(c.field) != c.new]
    if any(c.kind == "beacon" for c in changes):
        got = (await radio.beacon()).model_dump(mode="json")
        problems += [f"Beacon {c.field} reads back as {got.get(c.field)!r}"
                     for c in changes if c.kind == "beacon" and got.get(c.field) != c.new]
    names_to_check = {c.region: c.new for c in changes if c.kind == "region_name"}
    if any(c.kind == "aprs_path" for c in changes):
        if (got := await radio.aprs_path()) != desired.aprs_path:
            problems.append(f"APRS path reads back as {got!r}")
    for region, want in names_to_check.items():
        if (got := await radio.region_name(region)) != want:
            problems.append(f"Region {region + 1} name reads back as {got!r}")
    return problems


@dataclass
class SessionResult:
    changes: list[Change]
    backup: str | None = None
    written: list[str] = field(default_factory=list)
    dry_run: bool = False
    cancelled: bool = False
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "changes": [c.to_dict() for c in self.changes],
            "backup": self.backup,
            "written": len(self.written),
            "dry_run": self.dry_run,
            "cancelled": self.cancelled,
            "verify_problems": self.problems,
        }


Confirm = Callable[[list[Change]], bool]
Build = Callable[[Snapshot], Snapshot] | Callable[[Snapshot], Awaitable[Snapshot]]


async def write_session(
    radio: Radio,
    build: Build,
    *,
    command: str,
    label: str,
    confirm: Confirm,
    dry_run: bool = False,
    progress: snap_mod.Progress | None = None,
    current: Snapshot | None = None,
) -> SessionResult:
    """Run one write end to end. `build` turns a copy of the current state into the desired one."""
    current = current or await snap_mod.capture(radio, progress)
    desired = build(current.copy_deep())
    if hasattr(desired, "__await__"):
        desired = await desired  # type: ignore[misc]
    reconcile(current, desired)
    changes = sorted(diff(current, desired), key=lambda c: KIND_ORDER.index(c.kind))
    for c in changes:
        if c.kind == "region_name" and c.region == aprs_mod.SHARED_REGION and \
                c.new == aprs_mod.path_spill(desired.aprs_path):
            c.note = "the radio keeps the end of the APRS path there"
    result = SessionResult(changes=changes, dry_run=dry_run)
    if not changes or dry_run:
        return result
    if not confirm(changes):
        result.cancelled = True
        return result
    result.backup = snap_mod.save(current, f"before-{label}")
    try:
        await apply(radio, desired, changes, result.written)
    except KitError as e:
        store.append_log(command, result.backup, "partial", result.written)
        raise PartialWriteError(
            f"Stopped after {len(result.written)} of {len(changes)} changes: {e.message}",
            result.written, result.backup,
        ) from e
    except Exception as e:
        store.append_log(command, result.backup, "partial", result.written)
        raise PartialWriteError(
            f"Stopped after {len(result.written)} of {len(changes)} changes: {e}",
            result.written, result.backup,
        ) from e
    if progress:
        progress("Checking what was written")
    result.problems = await verify(radio, desired, changes)
    store.append_log(command, result.backup, "ok" if not result.problems else "partial",
                     result.written + result.problems)
    return result


__all__ = ["Change", "SessionResult", "diff", "apply", "verify", "write_session",
           "RadioError", "UserError"]
