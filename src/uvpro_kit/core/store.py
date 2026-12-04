"""Local per-user storage: identity, remembered radio, backups dir, write log.

Everything lives in the platform user-data dir (on macOS
`~/Library/Application Support/uvpro-kit`), never in the working directory.
Set `UVPRO_HOME` to use a different directory.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import yaml
from platformdirs import user_data_dir
from pydantic import BaseModel, Field, field_validator

from .errors import UserError

CALLSIGN_RE = re.compile(r"^[A-Z0-9]{3,6}$")


def home() -> Path:
    override = os.environ.get("UVPRO_HOME")
    path = Path(override) if override else Path(user_data_dir("uvpro-kit", appauthor=False))
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir() -> Path:
    path = home() / "backups"
    path.mkdir(exist_ok=True)
    return path


def log_path() -> Path:
    return home() / "uvpro.log"


def config_path() -> Path:
    return home() / "config.yaml"


class Identity(BaseModel):
    callsign: str
    ssid: int = Field(default=7, ge=0, le=15)
    symbol: str = "/["

    @field_validator("callsign")
    @classmethod
    def _callsign(cls, v: str) -> str:
        v = v.strip().upper()
        if not CALLSIGN_RE.match(v):
            raise ValueError("callsign must be 3 to 6 letters and digits")
        return v

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, v: str) -> str:
        if len(v) != 2:
            raise ValueError("APRS symbol must be exactly 2 characters, e.g. /[ or />")
        return v

    @property
    def full(self) -> str:
        return f"{self.callsign}-{self.ssid}" if self.ssid else self.callsign


class RadioRef(BaseModel):
    id: str
    name: str = "UV-PRO"


class Config(BaseModel):
    identity: Identity | None = None
    radio: RadioRef | None = None


def load_config() -> Config:
    path = config_path()
    if not path.exists():
        return Config()
    data = yaml.safe_load(path.read_text()) or {}
    return Config.model_validate(data)


def save_config(cfg: Config) -> Path:
    path = config_path()
    path.write_text(yaml.safe_dump(cfg.model_dump(exclude_none=True), sort_keys=False))
    return path


def require_identity(cfg: Config | None = None) -> Identity:
    cfg = cfg or load_config()
    if cfg.identity is None:
        raise UserError("No callsign set up yet.", "Run: uvpro setup")
    return cfg.identity


def require_radio_id(override: str | None = None, cfg: Config | None = None) -> str:
    if override:
        return override
    cfg = cfg or load_config()
    if cfg.radio is None:
        raise UserError("No radio chosen yet.", "Run: uvpro setup")
    return cfg.radio.id


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def append_log(command: str, backup: str | None, result: str, summary: list[str]) -> None:
    entry = {
        "at": now().isoformat(timespec="seconds"),
        "command": command,
        "backup": backup,
        "changes": len(summary),
        "result": result,
        "summary": summary,
    }
    with log_path().open("a") as f:
        f.write(json.dumps(entry) + "\n")


def read_log(limit: int | None = None) -> list[dict]:
    path = log_path()
    if not path.exists():
        return []
    entries = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return entries[-limit:] if limit else entries
