"""Shareable radio profiles (`*.uvpro.yaml`). Format: uvpro_kit/reference/profiles.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import aprs as aprs_mod
from . import settings_catalog
from .bands import BUILTIN_BANDS, Band, can_receive, can_transmit
from .channels import NAME_LEN, ChannelSpec, blank, from_spec, to_spec
from .errors import UserError
from .snapshot import Snapshot
from .store import Identity
from .tones import BANDWIDTHS, MODES, POWERS, format_offset, parse_choice, parse_tone, tone_to_yaml

SCHEMA_VERSION = 1
PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
PLACEHOLDERS = {"callsign", "ssid", "symbol"}
# Longest values placeholders can expand to, for checking lengths without an identity.
WORST_CASE = Identity(callsign="WWWWWW", ssid=15, symbol="//")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChannelIn(_Strict):
    slot: int | None = Field(default=None, ge=1, le=30)
    name: str = ""
    rx: float
    tx: float | None = None
    offset: float | None = None
    tone: Any = None
    rx_tone: Any = None
    power: str = "high"
    bandwidth: str = "wide"
    mode: str = "fm"
    scan: bool = False
    rx_only: bool = False


class RegionIn(_Strict):
    region: int = Field(ge=1, le=6)
    name: str = ""
    channels: list[ChannelIn] = Field(default_factory=list, max_length=30)


class AprsIn(_Strict):
    mode: str
    frequency: float | None = None
    region: int | None = Field(default=None, ge=1, le=6)
    slot: int = Field(default=30, ge=1, le=30)
    interval: int = aprs_mod.DEFAULT_INTERVAL
    message: str = ""
    path: str | None = None
    enabled: bool = True


class Profile(_Strict):
    uvpro_profile: int
    name: str = ""
    description: str = ""
    regions: list[RegionIn] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    aprs: AprsIn | None = None


def fill(text: str, identity: Identity) -> str:
    return aprs_mod.fill(text, identity)


def _loc(parts: tuple) -> str:
    out = ""
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out


REFERENCE = Path(__file__).parents[1] / "reference"


def reference_doc() -> str:
    return (REFERENCE / "profiles.md").read_text()


def example_text() -> str:
    return (REFERENCE / "moab.uvpro.yaml").read_text()


def load(path: str | Path) -> Profile:
    p = Path(path).expanduser()
    if not p.exists():
        raise UserError(f"No such file: {p}")
    return loads(p.read_text(), p.name)


def loads(text: str, label: str = "profile") -> Profile:
    """Parse and schema-check a profile given as YAML text."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise UserError(f"{label} is not valid YAML: {e}") from None
    if not isinstance(data, dict):
        raise UserError(f"{label} is not a uvpro profile (expected a mapping at the top).")
    version = data.get("uvpro_profile")
    if not isinstance(version, int):
        raise UserError(f"{label}: missing `uvpro_profile: {SCHEMA_VERSION}` at the top.")
    if version > SCHEMA_VERSION:
        raise UserError(
            f"{label} uses profile format {version}; this uvpro-kit reads up to {SCHEMA_VERSION}.",
            "Update with: uv tool upgrade uvpro-kit",
        )
    try:
        return Profile.model_validate(data)
    except ValidationError as e:
        problems = [f"{_loc(err['loc'])}: {err['msg']}" for err in e.errors()]
        listing = "\n  ".join(problems)
        raise UserError(f"{label} has {len(problems)} problem(s):\n  {listing}") from None


def _spec(ch: ChannelIn, identity: Identity) -> ChannelSpec:
    if ch.tx is not None and ch.offset is not None:
        raise UserError("give either tx or offset, not both")
    tx = ch.tx if ch.tx is not None else ch.rx + (ch.offset or 0.0)
    return ChannelSpec(
        name=fill(ch.name, identity),
        rx=round(ch.rx, 6),
        tx=round(tx, 6),
        tx_tone=parse_tone(ch.tone),
        rx_tone=parse_tone(ch.rx_tone),
        power=parse_choice(ch.power, POWERS, "power"),
        bandwidth=parse_choice(ch.bandwidth, BANDWIDTHS, "bandwidth"),
        mode=parse_choice(ch.mode, MODES, "mode"),
        scan=ch.scan,
        tx_disable=ch.rx_only,
    )


def _slots(region: RegionIn) -> list[tuple[int, ChannelIn]]:
    out, nxt = [], 0
    for ch in region.channels:
        slot = (ch.slot - 1) if ch.slot is not None else nxt
        out.append((slot, ch))
        nxt = slot + 1
    return out


def problems(profile: Profile, identity: Identity | None = None,
             bands: tuple[Band, ...] | list[Band] = BUILTIN_BANDS) -> list[str]:
    """Every semantic problem in the profile, as `location: message` lines."""
    ident = identity or WORST_CASE
    errs: list[str] = []

    def check_text(loc: str, text: str, limit: int) -> None:
        for ph in PLACEHOLDER_RE.findall(text):
            if ph not in PLACEHOLDERS:
                errs.append(f"{loc}: unknown placeholder {{{ph}}} (use callsign, ssid or symbol)")
        if len(fill(text, ident).encode("utf-8")) > limit:
            errs.append(f"{loc}: '{text}' is longer than {limit} characters once filled in")

    seen_regions: set[int] = set()
    for ri, region in enumerate(profile.regions):
        rloc = f"regions[{ri}]"
        if region.region in seen_regions:
            errs.append(f"{rloc}.region: region {region.region} is listed twice")
        seen_regions.add(region.region)
        check_text(f"{rloc}.name", region.name, NAME_LEN)
        used: set[int] = set()
        for ci, (slot, ch) in enumerate(_slots(region)):
            cloc = f"{rloc}.channels[{ci}]"
            if slot > 29:
                errs.append(f"{cloc}: runs past slot 30")
                continue
            if slot in used:
                errs.append(f"{cloc}: slot {slot + 1} is used twice")
            used.add(slot)
            check_text(f"{cloc}.name", ch.name, NAME_LEN)
            try:
                spec = _spec(ch, ident)
            except UserError as e:
                errs.append(f"{cloc}: {e.message}")
                continue
            if not can_receive(spec.rx, bands):
                errs.append(f"{cloc}.rx: {spec.rx:.4f} MHz is outside the radio's receive range")
            if not spec.tx_disable and not can_transmit(spec.tx, bands):
                errs.append(f"{cloc}.tx: {spec.tx:.4f} MHz is outside the radio's transmit bands "
                            "(add `rx_only: true` for a listen-only channel)")
    for name, value in profile.settings.items():
        try:
            settings_catalog.parse_value(name, value)
        except UserError as e:
            errs.append(f"settings.{name}: {e.message}")
    if profile.aprs and profile.aprs.mode != "off":
        a = profile.aprs
        path = a.path if a.path is not None else (
            aprs_mod.STANDARD_PATH if a.mode == "standard" else "")
        if aprs_mod.path_spill(path) is not None:
            for ri, region in enumerate(profile.regions):
                if region.region == aprs_mod.SHARED_REGION + 1 and region.name:
                    errs.append(f"regions[{ri}].name: region 3 can't be named while the APRS path "
                                f"({path}) is longer than 10 characters. {aprs_mod.REGION3_HINT}")
    if profile.aprs:
        a = profile.aprs
        errs += [f"aprs: {m}" for m in aprs_mod.check(_aprs_plan(a), bands)]
        check_text("aprs.message", a.message, aprs_mod.MESSAGE_LEN)
        if a.mode != "off":
            target = a.region or None
            for region in profile.regions:
                if region.region == target:
                    freq = a.frequency or aprs_mod.STANDARD_FREQ
                    for slot, ch in _slots(region):
                        if slot == a.slot - 1 and abs(ch.rx - freq) > 1e-6:
                            errs.append(f"aprs.slot: region {target} slot {a.slot} is already "
                                        f"used by channel '{ch.name}'")
    return errs


def _aprs_plan(a: AprsIn) -> aprs_mod.AprsPlan:
    return aprs_mod.AprsPlan(
        mode=a.mode, frequency=a.frequency,
        region=None if a.region is None else a.region - 1,
        slot=a.slot - 1, interval=a.interval, message=a.message, path=a.path,
        enabled=a.enabled,
    )


def to_desired(current: Snapshot, profile: Profile, identity: Identity | None,
               bands: tuple[Band, ...] | list[Band] = BUILTIN_BANDS) -> Snapshot:
    """The radio state after applying `profile`. Listed regions are replaced whole."""
    if errs := problems(profile, identity, bands):
        raise UserError(f"The profile has {len(errs)} problem(s):\n  " + "\n  ".join(errs))
    needs_identity = profile.aprs is not None and profile.aprs.mode != "off"
    needs_identity |= any(PLACEHOLDER_RE.search(r.name) or any(
        PLACEHOLDER_RE.search(c.name) for c in r.channels) for r in profile.regions)
    if needs_identity and identity is None:
        raise UserError("This profile needs your callsign.", "Run: uvpro setup")
    ident = identity or WORST_CASE
    desired = current.copy_deep()
    for region in profile.regions:
        r = region.region - 1
        slots = [blank(s) for s in range(30)]
        for slot, ch in _slots(region):
            slots[slot] = from_spec(_spec(ch, ident), slot, current.regions[r][slot])
        desired.regions[r] = slots
        desired.region_names[r] = fill(region.name, ident)
    for name, value in profile.settings.items():
        desired.settings[name] = settings_catalog.parse_value(name, value)
    if profile.aprs:
        aprs_mod.apply_plan(desired, _aprs_plan(profile.aprs), ident)
    return desired


def _unfill(text: str, identity: Identity | None) -> str:
    if identity and identity.callsign and identity.callsign in text:
        return text.replace(identity.callsign, "{callsign}")
    return text


def export(snap: Snapshot, identity: Identity | None, regions: list[int] | None = None,
           name: str = "") -> dict:
    """A profile dict describing the radio. `regions` are 1-based; default = non-empty ones."""
    out: dict[str, Any] = {"uvpro_profile": SCHEMA_VERSION, "name": name or "Exported profile",
                           "description": f"Exported from a UV-PRO on {snap.taken_at[:10]}"}
    region_list = []
    for r, slots in enumerate(snap.regions):
        if regions is not None and r + 1 not in regions:
            continue
        specs = [to_spec(d) for d in slots]
        if regions is None and not any(specs) and not snap.region_names[r]:
            continue
        chans, expected = [], 0
        for s, spec in enumerate(specs):
            if spec is None:
                continue
            ch: dict[str, Any] = {}
            if s != expected:
                ch["slot"] = s + 1
            ch["name"] = _unfill(spec.name, identity)
            ch["rx"] = spec.rx
            if off := format_offset(spec.rx, spec.tx):
                ch["offset"] = float(off)
            if spec.tx_tone is not None:
                ch["tone"] = tone_to_yaml(spec.tx_tone)
            if spec.rx_tone is not None:
                ch["rx_tone"] = tone_to_yaml(spec.rx_tone)
            if spec.power != "high":
                ch["power"] = spec.power
            if spec.bandwidth != "wide":
                ch["bandwidth"] = spec.bandwidth
            if spec.mode != "fm":
                ch["mode"] = spec.mode
            if spec.scan:
                ch["scan"] = True
            if spec.tx_disable:
                ch["rx_only"] = True
            chans.append(ch)
            expected = s + 1
        name = snap.region_names[r]
        if r == aprs_mod.SHARED_REGION and name == aprs_mod.path_spill(snap.aprs_path):
            name = ""  # not a real name: the end of the APRS path lives here
        region_list.append({"region": r + 1, "name": _unfill(name, identity), "channels": chans})
    if region_list:
        out["regions"] = region_list
    out["settings"] = {
        k: v for k, v in snap.settings.items()
        if k in settings_catalog.CATALOG and settings_catalog.CATALOG[k].shared
    }
    b = snap.beacon
    found = aprs_mod.beacon_channel(snap)
    if found:
        region, slot = found
        freq = snap.regions[region][slot].get("rx_freq")
        mode = "bss" if b.get("packet_format") == "BSS" else (
            "standard" if freq and abs(freq - aprs_mod.STANDARD_FREQ) < 1e-6 else "private")
        aprs: dict[str, Any] = {"mode": mode}
        if mode != "standard":
            aprs["frequency"] = freq
        aprs.update(region=region + 1, slot=slot + 1,
                    interval=b.get("location_share_interval", aprs_mod.DEFAULT_INTERVAL),
                    message=_unfill(b.get("beacon_message", ""), identity))
        if snap.aprs_path is not None:
            aprs["path"] = snap.aprs_path
        if not b.get("should_share_location"):
            aprs["enabled"] = False
        out["aprs"] = aprs
    return out


def dump_yaml(data: dict) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
