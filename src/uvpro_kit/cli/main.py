"""The `uvpro` command."""

from __future__ import annotations

import sys

import typer

from .. import __version__
from ..core.errors import KitError
from .commands import (
    aprs,
    backup,
    buttons,
    channels,
    live,
    profile,
    region,
    settings,
    setup,
    status,
)
from .common import err

app = typer.Typer(
    name="uvpro",
    help="Program and control a BTECH UV-PRO radio from your Mac over Bluetooth.\n\n"
    "New here? Start with: uvpro setup",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _version(value: bool) -> None:
    if value:
        print(f"uvpro-kit {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True,
                                 help="Show the version and exit."),
) -> None:
    pass


setup.register(app)
status.register(app)
backup.register(app)
app.add_typer(channels.app, name="channels")
app.add_typer(region.app, name="region")
app.add_typer(profile.app, name="profile")
app.add_typer(settings.app, name="settings")
app.add_typer(aprs.app, name="aprs")
live.register(app)
app.add_typer(buttons.app, name="buttons")


@app.command("mcp")
def mcp_cmd() -> None:
    """Run the MCP server (stdio) so Claude or another MCP client can use the radio.
    You don't run this by hand; your MCP client starts it. See the README.

    Example: uvpro mcp
    """
    from ..mcp.server import run as run_mcp

    run_mcp()


def run() -> None:
    try:
        app()
    except KitError as e:
        err.print(f"[red]Error:[/red] {e.message}")
        if e.hint:
            err.print(f"[dim]{e.hint}[/dim]")
        sys.exit(e.exit_code)
    except KeyboardInterrupt:
        err.print("Stopped.")
        sys.exit(130)
