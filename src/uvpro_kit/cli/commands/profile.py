"""profile export|validate|apply"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer

from ...core import ops, snapshot, store
from ...core import profile as prof
from ...core.bands import BUILTIN_BANDS
from ...core.errors import UserError
from ...core.radio import Radio
from ..common import (
    DryRunOpt,
    JsonOpt,
    RadioOpt,
    YesOpt,
    connected,
    emit_json,
    note,
    out,
    write,
)

app = typer.Typer(help="Shareable radio setups: export yours, validate one, apply one.",
                  no_args_is_help=True)


def _regions(text: str | None) -> list[int] | None:
    if not text:
        return None
    try:
        out_ = [int(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise UserError("--regions takes numbers like 1,2") from None
    if any(not 1 <= r <= 6 for r in out_):
        raise UserError("Regions are 1-6.")
    return out_


@app.command("export")
def export(
    output: Path | None = typer.Option(
        None, "--output", "-o", help="File to write (default: print)."
    ),
    regions: str | None = typer.Option(None, help="Only these regions, e.g. 1,2 (default: all in "
                                                  "use)."),
    name: str = typer.Option("", help="A title for the profile."),
    radio: RadioOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Describe the radio's setup as a profile file you can share. Your callsign is replaced
    with {callsign}.

    Example: uvpro profile export -o moab.uvpro.yaml --regions 1,2 --name "Moab 2027"
    """
    async def main():
        async with connected(radio) as rd:
            return await snapshot.capture(rd, note)

    snap = asyncio.run(main())
    identity = store.load_config().identity
    data = prof.export(snap, identity, _regions(regions), name)
    text = prof.dump_yaml(data)
    if output:
        output.write_text(text)
    if as_json:
        emit_json({"file": str(output) if output else None, "profile": data})
    elif output:
        out.print(f"Wrote {output}")
    else:
        print(text, end="")


@app.command("validate")
def validate(file: Path = typer.Argument(..., help="A .uvpro.yaml file."),
             as_json: JsonOpt = False) -> None:
    """Check a profile without touching the radio. Lists every problem at once.

    Example: uvpro profile validate moab.uvpro.yaml
    """
    p = prof.load(file)
    problems = prof.problems(p, store.load_config().identity, BUILTIN_BANDS)
    if as_json:
        emit_json({"file": str(file), "valid": not problems, "problems": problems})
    elif problems:
        out.print(f"[red]{len(problems)} problem(s) in {file}:[/red]")
        for line in problems:
            out.print(f"  {line}")
    else:
        regions = ", ".join(str(r.region) for r in p.regions) or "none"
        out.print(f"[green]{file} is valid.[/green] Regions: {regions}. "
                  f"Settings: {len(p.settings)}. APRS: {p.aprs.mode if p.aprs else 'unchanged'}.")
    if problems:
        raise typer.Exit(1)


@app.command("apply")
def apply(
    file: Path = typer.Argument(..., help="A .uvpro.yaml file."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Program the radio from a profile. Shows every change and asks before writing.
    Regions the profile lists are replaced whole; others are left alone.

    Example: uvpro profile apply moab.uvpro.yaml
    """
    p = prof.load(file)
    identity = store.load_config().identity

    async def prepare(rd: Radio):
        try:
            bands = await rd.bands() or BUILTIN_BANDS
        except Exception:
            bands = BUILTIN_BANDS
        return ops.apply_profile(p, identity, bands)

    write(radio, lambda s: s, prepare=prepare, command=f"profile apply {file.name}",
          label=f"apply-{file.stem.split('.')[0]}", yes=yes, dry_run=dry_run, as_json=as_json)


@app.command("example")
def example(
    output: Path | None = typer.Option(
        None, "--output", "-o", help="File to write (default: print)."
    ),
    as_json: JsonOpt = False,
) -> None:
    """Print an example profile to start your own from.

    Example: uvpro profile example -o my-trip.uvpro.yaml
    """
    text = prof.example_text()
    if output:
        output.write_text(text)
    if as_json:
        emit_json({"file": str(output) if output else None, "profile_yaml": text})
    elif output:
        out.print(f"Wrote {output}")
    else:
        print(text, end="")
