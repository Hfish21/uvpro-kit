"""buttons list|set|press"""

from __future__ import annotations

import typer
from benlink.protocol.command.pf import PFActionType, PFEffectType

from ...core import store
from ...core.errors import UserError
from ...core.radio import Radio
from ..common import DryRunOpt, JsonOpt, RadioOpt, YesOpt, emit_json, out, run_radio, table, write

app = typer.Typer(help="What each button press does, and pressing functions remotely.",
                  no_args_is_help=True)

EFFECTS = [e.name.lower() for e in PFEffectType]
ACTIONS = [a.name.lower() for a in PFActionType if a.name != "INVALID"]


def _effect(name: str) -> str:
    n = name.strip().lower().replace("-", "_")
    if n not in EFFECTS:
        raise UserError(f"Unknown function '{name}'.", "Choices: " + ", ".join(EFFECTS))
    return n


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
    eff, act = _effect(effect), action.strip().lower()

    def build(current):
        if current.buttons is None:
            raise UserError("Couldn't read the button table from this radio.")
        for b in current.buttons:
            if b["button"] == button and b["action"] == act:
                b["effect"] = eff
                return current
        raise UserError(f"Button {button} has no '{action}' press slot.",
                        "See the slots with: uvpro buttons list")

    write(radio, build, command=f"buttons set {button} {action} {effect}", label="buttons",
          yes=yes, dry_run=dry_run, as_json=as_json)


@app.command("press")
def press(effect: str = typer.Argument(..., help="Function to run, e.g. toggle_ab_ch."),
          radio: RadioOpt = None, as_json: JsonOpt = False) -> None:
    """Run a button function remotely, as if you'd pressed the button.

    Example: uvpro buttons press send_location
    """
    eff = _effect(effect)

    async def go(rd: Radio):
        await rd.press(eff)

    run_radio(radio, go)
    store.append_log(f"buttons press {eff}", None, "ok", [f"Pressed {eff}"])
    if as_json:
        emit_json({"pressed": eff})
    else:
        out.print(f"Pressed {eff}.")
