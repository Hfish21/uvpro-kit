"""region list|use|rename"""

from __future__ import annotations

import typer

from ...core import store
from ...core.channels import NAME_LEN, is_empty
from ...core.errors import UserError
from ...core.radio import Radio
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    emit_json,
    note,
    out,
    region_arg,
    run_radio,
    table,
    write,
)

app = typer.Typer(help="The radio's 6 regions (banks of 30 channels).", no_args_is_help=True)


@app.command("list")
def list_cmd(
    counts: bool = typer.Option(False, "--counts", help="Also count channels (reads every region, "
                                                      "about 30 seconds)."),
    radio: RadioOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """List regions with their names; the active one is marked.

    Example: uvpro region list --counts
    """
    async def gather(rd: Radio):
        names = await rd.region_names()
        active = await rd.active_region()
        used: list[int | None] = [None] * len(names)
        if counts:
            for r in range(len(names)):
                note(f"Counting region {r + 1}")
                async with rd.in_region(r):
                    used[r] = sum(1 for c in await rd.channels()
                                  if not is_empty(c.model_dump(mode="json")))
        return names, active, used

    names, active, used = run_radio(radio, gather)
    rows = [{"region": i + 1, "name": n, "active": i == active, "channels": used[i]}
            for i, n in enumerate(names)]
    if as_json:
        emit_json(rows)
        return
    cols = ["Region", "Name", "Active"] + (["Channels"] if counts else [])
    out.print(table(None, cols, [[r["region"], r["name"] or "-", "*" if r["active"] else ""]
                                 + ([r["channels"]] if counts else []) for r in rows]))


@app.command("use")
def use(region: int = typer.Argument(..., help="Region 1-6."), radio: RadioOpt = None,
        as_json: JsonOpt = False) -> None:
    """Switch the radio to another region.

    Example: uvpro region use 2
    """
    r = region_arg(region, 0)

    async def go(rd: Radio):
        before = await rd.active_region()
        await rd.use_region(r)
        return before

    before = run_radio(radio, go)
    store.append_log(f"region use {region}", None, "ok",
                     [f"Active region: {before + 1} -> {region}"])
    if as_json:
        emit_json({"active_region": region})
    else:
        out.print(f"Radio is now on region {region}.")


@app.command("rename")
def rename(
    region: int = typer.Argument(..., help="Region 1-6."),
    name: str = typer.Argument(..., help="Up to 10 characters."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Give a region a name, shown on the radio's screen.

    Example: uvpro region rename 2 MOAB
    """
    r = region_arg(region, 0)
    if len(name.encode("utf-8")) > NAME_LEN:
        raise UserError(f"Region names are at most {NAME_LEN} characters.")

    def build(current):
        current.region_names[r] = name
        return current

    write(radio, build, command=f"region rename {region} {name}", label=f"rename-region-{region}",
          yes=yes, dry_run=dry_run, as_json=as_json)
