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
    ops.py         what each command does, shared by the CLI and the MCP server
  cli/           Typer commands. Formatting and prompts only; logic lives in core/.
  mcp/server.py  MCP tools (FastMCP, stdio). Thin wrappers over core/ops.py.
  reference/     profile format doc and example (shipped in the package, served over MCP)
tests/           pure-logic tests, no radio
docs/commands.md generated, never edit by hand
```

## Rules

- **Every write goes through `changes.write_session`.** It snapshots the radio, builds the
  desired state, diffs, previews, backs up, writes only what differs, verifies, and logs. A new
  command that changes radio config writes a `build(current) -> desired` function and calls
  `cli.common.write`. Don't call radio setters directly from a command. The exceptions are live
  controls with no stored state: volume, FM, region switch.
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
2. Put what the command does in `core/ops.py`: a `build(current) -> desired` function for a
   write, or an async read helper.
3. Add the CLI command in the matching `cli/commands/*.py` with `JsonOpt` (and `RadioOpt`,
   `YesOpt`, `DryRunOpt` if it writes) and an `Example:` line.
4. Add the MCP tool in `mcp/server.py`. Writes take `confirm: bool = False` and go through
   `_write`. Add the CLI-to-tool pair to `CLI_TO_TOOL` in `tests/test_mcp.py`; the test fails
   until you do.
5. Add a test for any pure logic. Regenerate `docs/commands.md`.

## MCP behaviour

- Configuration writes preview by default; `confirm=true` writes. The preview's snapshot is
  reused by a confirming call within 3 minutes, so the confirmed write skips the 20 to 45
  second read.
- Live controls (volume, FM, region switch) act immediately, as in the CLI.
- One lock serializes radio access; the radio takes one Bluetooth connection at a time.

## Protocol notes

The radio speaks the Benshi protocol over Bluetooth LE. [benlink](https://github.com/khusmann/benlink)
decodes most of it and is pinned to a commit in `pyproject.toml`, because the PyPI release
predates firmware 0.9.2. Commands benlink has no message bodies for are sent as raw frames in
`core/radio.py`. Their layouts come from HTCommander's
[protocol reference](https://github.com/Ylianst/HTCommander/blob/main/docs/blogs/radio-command-protocol.md).

Verified on a real radio (firmware 144):

- every command except `setup`, which is interactive (its parts were run separately)
- the MCP server over a real stdio client: status, regions, preview, confirmed write, clear
- channels, settings, beacon, region names, APRS path, volume, FM, button table
- full backup in 20 to 45 seconds; restore matches the backup in every field
- APRS beaconing with nothing connected, every 60 s on the beacon slot

Radio quirks the code works around:

- **Intermittent advertising.** A scan can take up to about 11 s to see the radio, so it
  listens for up to 15.
- **FM.** A tune is ignored while FM is off. A seek gets no reply, so the code polls status.
- **Remote button press.** `DO_PROG_FUNC` is refused (`INVALID_PARAMETER`) for every effect
  tried, so it isn't offered.
- **Region switching resets the selected channel.** The change engine switches region before
  writing settings.
- **A long APRS path overwrites region 3's name.** Writing a path over 10 bytes copies the
  extra bytes into region 3's name (`WIDE1-1,WIDE2-1` leaves it as "DE2-1"). The path itself
  is stored in full. The change engine rewrites region 3's name after any long path, and
  verify checks both.
- **Writes to the region the radio is showing can be dropped or corrupted.** Applying a profile
  left region 2 (the active one) with garbage from slot 5 on, and erased-flash junk every 5th
  slot. Every channel write is now read straight back and retried, up to 3 times.
- **Erased-flash bytes in empty slots.** Never-written slots can hold `FF FF` at a 32-byte
  stride, and other junk such as non-zero padding bits. benlink can't parse them, and a parse
  failure inside the Bluetooth callback drops the reply. `transport` cleans channel replies
  first and reads any record benlink still can't parse as an empty slot. Junk that does parse
  (for example a 269 MHz no-name channel) shows up as a channel until a restore or apply
  clears it.

Not yet exercised: a fixed beacon channel (`auto_share_loc_ch` set to a number).

APRS end to end: a beacon configured by `aprs setup --mode standard` (path
`WIDE1-1,WIDE2-1`) appeared on aprs.fi. Before the path was set, none did. Indoors at a desk,
reception is patchy: about 1 in 25 beacons got through, and none in a later 3-beacon window
watched live on APRS-IS (`rotate.aprs2.net:14580`, receive-only login, filter `b/<CALL>*`).
aprs.fi blocks automated fetches, so check from a script through APRS-IS.

The two macOS pairing steps are the most common failure. `core/transport.translate` maps each
symptom to its fix.

## Testing on hardware

The test suite never touches a radio. When testing a change on your own radio:

- take a backup first;
- don't leave APRS beaconing on 144.390 at short intervals while the radio sits on a desk;
- turn it off with `uvpro aprs off`.
