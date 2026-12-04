"""Enforces the CLI contract: every command takes --json, every help has an example, and the
committed command reference matches the app."""

from pathlib import Path

import typer
from typer.testing import CliRunner

from uvpro_kit.cli.docs import render
from uvpro_kit.cli.main import app

ROOT = Path(__file__).parents[1]


def leaf_commands():
    def walk(cmd, path):
        if hasattr(cmd, "commands"):
            for name, sub in cmd.commands.items():
                yield from walk(sub, [*path, name])
        else:
            yield " ".join(path), cmd

    yield from walk(typer.main.get_command(app), [])


# `setup` is a guided interactive prompt and `mcp` is the MCP server itself: neither has
# anything to emit as JSON.
INTERACTIVE = {"setup", "mcp"}


def test_every_command_has_json():
    missing = [name for name, cmd in leaf_commands()
               if name not in INTERACTIVE and not any("--json" in p.opts for p in cmd.params)]
    assert missing == [], f"commands without --json: {missing}"


def test_every_command_has_example():
    missing = [name for name, cmd in leaf_commands()
               if "Example: uvpro" not in (cmd.help or "")]
    assert missing == [], f"commands without an example: {missing}"


def test_command_reference_is_current():
    committed = (ROOT / "docs" / "commands.md").read_text()
    fix = "uv run python -m uvpro_kit.cli.docs"
    assert committed == render(), f"docs/commands.md is stale: run `{fix}`"


def test_validate_offline():
    runner = CliRunner()
    example = ROOT / "src" / "uvpro_kit" / "reference" / "moab.uvpro.yaml"
    ok = runner.invoke(app, ["profile", "validate", str(example)])
    assert ok.exit_code == 0, ok.output
    bad = runner.invoke(app, ["profile", "validate", "--json", str(ROOT / "tests" / "data" /
                                                                   "chirp-sample.csv")])
    assert bad.exit_code != 0


def test_readme_length():
    assert len((ROOT / "README.md").read_text().splitlines()) < 300
