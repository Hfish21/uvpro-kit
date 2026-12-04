<p align="center">
  <img src="docs/assets/uv-pro-logo.png" alt="Pixel-art UV-PRO handheld radio" width="220">
</p>

<h1 align="center">UV Pro Kit</h1>

Program and control a **BTECH UV-PRO** handheld radio from your Mac over Bluetooth, the way
CHIRP programs a Baofeng over a cable. Give channels real names, load repeater lists, share one
setup file with your group, and set up APRS position sharing, all from the Terminal.

> **Status:** early and tested on one radio (firmware 144). It backs up the radio before every
> change, so anything it does can be undone.

You need a ham license to transmit with any of this.

## What it can do

- Name channels, set repeater offsets and CTCSS/DCS tones without touching the radio's keypad.
- Import and export **CHIRP CSV** files, so your existing Baofeng lists and CHIRP's repeater
  lookups still work.
- Use all **6 regions** (banks of 30 channels) as trip profiles: "HOME", "MOAB", and so on.
- Share a **profile file** with friends. Everyone runs one command and gets the same channel
  plan. Your callsign is filled in from your own setup, never from the file.
- Set up **APRS** or **BSS** position sharing for the group. The radio beacons on its own once
  it's set up; you don't need a phone or laptop in the field.
- Change settings by name (squelch, VOX, power saving and so on), back up and restore, control
  volume and the FM receiver, remap buttons.
- Let **Claude** (or any MCP client) do all of this for you in plain English. It shows you the
  changes and asks before writing anything. See [Use it from Claude](#use-it-from-claude-mcp).

## Install (once)

Open **Terminal** (press Cmd-Space, type Terminal, press Enter) and paste these two lines, one
at a time:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Close Terminal, open it again, then:

```bash
uv tool install git+https://github.com/Hfish21/uvpro-kit
```

Check it worked:

```bash
uvpro --help
```

To update later: `uv tool upgrade uvpro-kit`.

## Set up (once)

1. Switch the radio on. If the BTECH phone app is connected to it, close the app or switch off
   your phone's Bluetooth. The radio only talks to one device at a time.
2. Run:

   ```bash
   uvpro setup
   ```

   It asks for your callsign, an APRS SSID (7 is normal for a handheld) and a map symbol. These
   are saved only on your Mac. Then it finds your radio and checks pairing.

### Pairing

A Mac needs two pairing steps for this radio. `uvpro setup` and `uvpro pair` walk you
through them:

1. Put the radio in **pairing mode**. Open **System Settings > Bluetooth**, find **UV-PRO** under
   Nearby Devices, and click **Connect**.
2. Put the radio in **pairing mode once more**. The first time `uvpro` talks to it, the Mac
   finishes pairing.

After that it just works. Run `uvpro pair` any time something seems off.

## Everyday use

See what's on the radio:

```bash
uvpro status                      # battery, region, channel, GPS
uvpro region list                 # the 6 regions and their names
uvpro channels list --region 1    # channels in region 1
```

Add or change one channel:

```bash
uvpro channels set 4 --name "MOAB RPT" --rx 146.76 --offset -0.6 --tone 100
```

Load a repeater list you made in CHIRP (in CHIRP: File > Export to CSV):

```bash
uvpro channels import my-repeaters.csv --region 3
```

Every command that changes the radio first shows exactly what will change and asks you to
confirm. Add `--dry-run` to only look, or `--yes` to skip the question.

## Sharing a setup with your group

Export your radio's setup to a file:

```bash
uvpro profile export --regions 3 --name "Moab 2027" -o moab.uvpro.yaml
```

Send `moab.uvpro.yaml` to your friends by text, email or whatever. Each of them runs:

```bash
uvpro profile apply moab.uvpro.yaml
```

Their radio gets the same channels, names, tones and group APRS setup, with their own callsign.
Regions listed in the file are replaced; other regions are left alone.

You can also write a profile by hand. See the [profile reference](src/uvpro_kit/reference/profiles.md) and the
[example profile](src/uvpro_kit/reference/moab.uvpro.yaml), or print the example with
`uvpro profile example`. Check one without a radio:

```bash
uvpro profile validate moab.uvpro.yaml
```

## Position sharing (APRS)

Three ways to share positions, all set up in one command:

| Mode | What it does |
| --- | --- |
| `standard` | APRS on 144.390 MHz. Goes through the national APRS network, so people at home can follow you on [aprs.fi](https://aprs.fi) where there's coverage. |
| `private` | APRS on a simplex frequency your group picks. Radio-to-radio only. |
| `bss` | BTECH's own format on a frequency you pick. Only works between BTECH-family radios. |

```bash
uvpro aprs setup --mode standard --interval 300 --message "{callsign} trail"
uvpro aprs show
uvpro aprs off      # stop beaconing; everything else stays set up
uvpro aprs on
```

The radio beacons on the channel it's set to, so the setup selects the beacon channel for you.
Standard mode uses the two-hop path `WIDE1-1,WIDE2-1`. The radio stores anything past 10
characters of the path in region 3's name, so while it's set, region 3 can't have a name.
Messaging isn't supported yet.

## Use it from Claude (MCP)

UV Pro Kit includes an MCP server, so Claude (or any MCP client) can program the radio for
you: "put these repeaters in region 2 and turn on group tracking". The assistant always shows
you the exact changes and asks before writing, and a backup is still taken first.

Do the [setup](#set-up-once) above first, then connect your client.

**Claude Code:**

```bash
claude mcp add uvpro --scope user -- uvpro mcp
```

**Claude Desktop:** open Settings > Developer > Edit Config, and add this to
`claude_desktop_config.json` (run `which uvpro` in Terminal to get your path, and replace
`YOUR-NAME`):

```json
{
  "mcpServers": {
    "uvpro": { "command": "/Users/YOUR-NAME/.local/bin/uvpro", "args": ["mcp"] }
  }
}
```

Restart Claude Desktop. If macOS asks whether Claude may use Bluetooth, allow it.

Other MCP clients: run `uvpro mcp` as a stdio server.

## Backups and undo

Every change takes a full backup first. You can also take one any time:

```bash
uvpro backup create --label before-trip
uvpro backup list
uvpro backup restore <id from the list>
uvpro log                          # what was changed, when, and which backup came before it
```

Backups, the log and your callsign live in `~/Library/Application Support/uvpro-kit/`, never in
your current folder.

## Troubleshooting

| You see | Do this |
| --- | --- |
| `Bluetooth is off on this Mac` | Turn Bluetooth on from the menu bar. |
| `Can't find the radio` | Switch it on, bring it close, close the BTECH phone app. |
| `dropped the connection while setting up` | Pair in System Settings first: run `uvpro pair`. |
| `needs one more pairing step` | Put the radio in pairing mode and run the command again. |
| `The radio stopped answering` | Move closer and retry. If a write was interrupted, `uvpro log` shows which backup to restore. |

Reading the whole radio takes about 30 seconds, so commands that change things take a moment
before showing you the changes.

## All commands

Every command has `--help` with an example, and `--json` for scripts. Exit codes: 0 ok,
1 bad input, 2 wrong arguments, 3 radio or Bluetooth problem, 4 write interrupted. The full list is in
[docs/commands.md](docs/commands.md).

## Contributing

See [docs/development.md](docs/development.md). It's written for people and for AI coding
assistants.

## Credits

Built on [benlink](https://github.com/khusmann/benlink), which reverse-engineered the radio's
Bluetooth protocol, with protocol details cross-checked against
[HTCommander](https://github.com/Ylianst/HTCommander). Not affiliated with BTECH or Benshi.
Licensed under Apache-2.0.
