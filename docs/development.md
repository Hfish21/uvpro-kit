# Development

For contributors and their AI assistants. Read this before changing code.

## Setup

```bash
git clone git@github.com:Hfish21/uvpro-kit.git && cd uvpro-kit
uv sync
uv run uvpro --help
uv run pytest
uv run ruff check
```

## Layout

```text
src/uvpro_kit/
  core/          the library. No printing, no prompts. The MCP server (planned) will use this.
    transport.py   Bluetooth: scan, connect, raw frames, turning errors into plain causes
    radio.py       every radio operation, including region switching
    snapshot.py    the full radio state; backups are saved snapshots
    changes.py     the change engine: diff, apply, verify, log
    profile.py     profile schema, validation, apply, export
    chirp.py       CHIRP CSV import/export
    aprs.py        position-sharing presets
    channels.py    friendly channel view <-> benlink channel dumps
    tones.py, bands.py, settings_catalog.py, store.py, errors.py
  cli/           Typer commands. Formatting and prompts only; logic lives in core/.
tests/           pure-logic tests, no radio
docs/commands.md generated, never edit by hand
```

## Rules

- **Every write goes through `changes.write_session`.** It snapshots the radio, builds the
  desired state, diffs, previews, backs up, writes only what differs, verifies, and logs. A new
  command that changes radio config writes a `build(current) -> desired` function and calls
  `cli.common.write`. Don't call radio setters directly from a command. The exceptions are live
  controls with no stored state: volume, FM, button press, region switch.
- **Every command takes `--json`** and has `Example: uvpro ...` in its help. Tests enforce both.
- **Regenerate the command reference** after changing any command's help:
  `uv run python -m uvpro_kit.cli.docs`. A test fails if it's stale.
- **No personal data in the repo.** Callsigns, Bluetooth ids and backups live in the user data
  dir (`UVPRO_HOME` overrides it). Test fixtures use made-up callsigns.
- **Users count from 1** (regions 1-6, slots 1-30); the protocol counts from 0. Convert at the
  CLI edge with `region_arg` and `slot_arg`.

## Adding a command

1. Put any radio operation in `core/radio.py`, and any state it owns in `Snapshot` plus `diff`
   and `apply` in `core/changes.py`.
2. Add the command in the matching `cli/commands/*.py` with `JsonOpt` (and `RadioOpt`, `YesOpt`,
   `DryRunOpt` if it writes) and an `Example:` line.
3. Add a test for any pure logic. Regenerate `docs/commands.md`.

## Protocol notes

The radio speaks the Benshi protocol over Bluetooth LE. [benlink](https://github.com/khusmann/benlink)
decodes most of it and is pinned to a commit in `pyproject.toml`, because the PyPI release
predates firmware 0.9.2. Commands benlink has no message bodies for are sent as raw frames in
`core/radio.py`. Their layouts come from HTCommander's
[protocol reference](https://github.com/Ylianst/HTCommander/blob/main/docs/blogs/radio-command-protocol.md).

Things verified on a real radio (firmware 144):

- read and write channels, settings and beacon
- region switching and region names
- full backup in about 30 seconds
- standalone APRS beaconing with nothing connected

Not yet exercised on hardware:

- APRS path
- volume
- FM radio
- programmable buttons
- frequency ranges
- a fixed beacon channel (`auto_share_loc_ch` set to a number)

The two macOS pairing steps are the most common failure. `core/transport.translate` maps each
symptom to its fix.

## Testing on hardware

The test suite never touches a radio. When testing a change on your own radio:

- take a backup first;
- don't leave APRS beaconing on 144.390 at short intervals while the radio sits on a desk;
- turn it off with `uvpro aprs off`.
