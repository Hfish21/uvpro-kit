"""buttons list|set"""

from __future__ import annotations

import typer

from ...core import ops
from ..common import DryRunOpt, JsonOpt, RadioOpt, YesOpt, emit_json, out, run_radio, table, write

app = typer.Typer(help="What each button press does on the radio.",
                  no_args_is_help=True)

EFFECTS, ACTIONS = ops.EFFECTS, ops.ACTIONS


@app.command("list")
def list_cmd(radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Show which function each button press runs.

    Example: uvpro buttons list
    """
    items = run_radio(radio, lambda rd: rd.buttons())
    if as_json:
        emit_json([b.__dict__ for b in items])
        return
    out.print(table(None, ["Button", "Press", "Function"],
                    [[b.button, b.action, b.effect] for b in items]))
    out.print(f"[dim]Functions: {', '.join(EFFECTS)}[/dim]")


@app.command("set")
def set_cmd(
    button: int = typer.Argument(..., help="Button number from `uvpro buttons list`."),
    action: str = typer.Argument(..., help="Press type: " + ", ".join(ACTIONS)),
    effect: str = typer.Argument(..., help="Function, e.g. send_location or toggle_fm."),
    radio: RadioOpt = None,
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Change what a button press does. Only presses the radio already lists can be changed.

    Example: uvpro buttons set 1 long send_location
    """
    build = ops.set_button(button, action, effect)

    write(radio, build, command=f"buttons set {button} {action} {effect}", label="buttons",
          yes=yes, dry_run=dry_run, as_json=as_json)
