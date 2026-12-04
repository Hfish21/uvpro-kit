# Profile files

A profile (`something.uvpro.yaml`) describes some or all of a radio's setup so it can be shared.
The full example is [moab.uvpro.yaml](moab.uvpro.yaml); print it with `uvpro profile example`.

```bash
uvpro profile export -o mine.uvpro.yaml   # from your radio
uvpro profile validate mine.uvpro.yaml    # check it, no radio needed
uvpro profile apply mine.uvpro.yaml       # program a radio from it
```

## How applying works

Each **region** listed in the file is replaced whole: its 30 slots end up exactly as the file
says, and slots the file doesn't mention are emptied. Regions not in the file are left alone.
**Settings** listed are set; the rest are unchanged. **aprs**, if present, sets up position
sharing. Applying the same file twice changes nothing the second time.

## Top level

| Key | Required | Meaning |
| --- | --- | --- |
| `uvpro_profile` | yes | Format version. Currently `1`. |
| `name`, `description` | no | Free text. |
| `regions` | no | List of regions, below. |
| `settings` | no | Setting names and values. `uvpro settings list` shows every name. |
| `aprs` | no | Position sharing, below. |

Unknown keys are errors, so a typo never passes silently.

## A region

| Key | Meaning |
| --- | --- |
| `region` | 1 to 6. |
| `name` | Shown on the radio, up to 10 characters. |
| `channels` | Up to 30 channels. They fill slots in order unless a channel gives `slot`. |

## A channel

| Key | Default | Meaning |
| --- | --- | --- |
| `name` | empty | Up to 10 characters. |
| `rx` | required | Receive frequency, MHz. |
| `offset` | none | Repeater offset in MHz, for example `-0.6` or `+5`. |
| `tx` | same as rx | Transmit frequency, instead of `offset`. |
| `tone` | none | Transmit tone: CTCSS like `100.0`, or DCS like `D023`. |
| `rx_tone` | none | Receive tone, same format. |
| `power` | `high` | `high`, `medium` or `low`. |
| `bandwidth` | `wide` | `wide` or `narrow`. |
| `mode` | `fm` | `fm` or `am`. |
| `scan` | `false` | Include in scanning. |
| `rx_only` | `false` | Listen-only, for example NOAA weather. |
| `slot` | next free | Put this channel in a specific slot, 1 to 30. |

## aprs

| Key | Default | Meaning |
| --- | --- | --- |
| `mode` | required | `standard`, `private`, `bss` or `off`. |
| `frequency` | 144.390 | Required for `private` and `bss`. |
| `region`, `slot` | active region, slot 30 | Where the beacon channel goes. |
| `interval` | 300 | Seconds between beacons, a multiple of 10. |
| `message` | empty | Beacon comment, up to 18 characters. |
| `enabled` | `true` | `false` sets everything up but doesn't beacon until `uvpro aprs on`. |
| `path` | `WIDE1-1,WIDE2-1` for standard, none otherwise | Digipeater path. Over 10 characters, it takes over region 3's name, so region 3 can't be named. |

## Your callsign

Profiles never contain anyone's callsign. Write `{callsign}`, `{ssid}` or `{symbol}` in a
channel name, region name or beacon message and each person's own value is filled in when they
apply it. `profile export` swaps your callsign for `{callsign}` automatically.
