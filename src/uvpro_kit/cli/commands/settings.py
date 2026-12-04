"""settings list|get|set"""

from __future__ import annotations

import typer

from ...core import settings_catalog as cat
from ...core.errors import UserError
from ...core.radio import Radio
from ..common import DryRunOpt, JsonOpt, RadioOpt, YesOpt, emit_json, out, run_radio, table, write

app = typer.Typer(help="Radio settings by plain name: squelch, VOX, screen timeout and more.",
                  no_args_is_help=True)


async def _read(rd: Radio) -> dict:
    return (await rd.settings()).model_dump(mode="json")


@app.command("list")
def list_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show every setting with its value and allowed values.

    Example: uvpro settings list
    """
    values = run_radio(radio, _read)
    rows = [{"name": n, "value": values.get(n), "allowed": i.allowed(), "description":
             i.description, "shared_in_profiles": i.shared} for n, i in cat.CATALOG.items()]
    if as_json:
        emit_json(rows)
        return
    out.print(table(None, ["Setting", "Value", "Allowed", "What it does"],
                    [[r["name"], cat.format_value(r["name"], r["value"]), r["allowed"],
                      r["description"]] for r in rows]))


@app.command("get")
def get(name: str = typer.Argument(..., help="Setting name from `uvpro settings list`."),
        radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show one setting.

    Example: uvpro settings get squelch_level
    """
    info = cat.info(name)
    value = run_radio(radio, _read).get(name)
    if as_json:
        emit_json({"name": name, "value": value, "allowed": info.allowed()})
    else:
        out.print(f"{name} = {cat.format_value(name, value)}   [dim]({info.allowed()}; "
                  f"{info.description})[/dim]")


@app.command("set")
def set_cmd(
    pairs: list[str] = typer.Argument(..., help="One or more name=value pairs."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Change one or more settings.

    Example: uvpro settings set squelch_level=3 vox_en=off
    """
    updates = {}
    for pair in pairs:
        if "=" not in pair:
            raise UserError(f"'{pair}' should look like name=value.")
        name, raw = pair.split("=", 1)
        updates[name.strip()] = cat.parse_value(name.strip(), raw.strip())

    def build(current):
        current.settings.update(updates)
        return current

    write(radio, build, command="settings set " + " ".join(pairs), label="settings", yes=yes,
          dry_run=dry_run, as_json=as_json)
