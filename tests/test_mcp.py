"""MCP contract: a tool for every CLI capability, previews write nothing, offline tools work."""

from contextlib import asynccontextmanager

import pytest
import typer
from fastmcp import Client

from uvpro_kit.cli.main import app
from uvpro_kit.core import profile as prof
from uvpro_kit.core import store
from uvpro_kit.mcp import server

# CLI command -> MCP tool. setup, pair and watch need a person or a stream; mcp is the server.
CLI_TO_TOOL = {
    "scan": "find_radios", "status": "radio_status", "log": "write_log",
    "position": "gps_position", "volume": "volume",
    "identity show": "get_identity", "identity set": "set_identity",
    "backup create": "create_backup", "backup list": "list_backups",
    "backup show": "show_backup", "backup restore": "restore_backup",
    "channels list": "list_channels", "channels set": "set_channel",
    "channels clear": "clear_channel", "channels import": "import_channels_csv",
    "channels export": "export_channels_csv",
    "region list": "list_regions", "region use": "use_region", "region rename": "rename_region",
    "profile export": "export_profile", "profile validate": "validate_profile",
    "profile apply": "apply_profile", "profile example": "profile_format",
    "settings list": "list_settings", "settings get": "get_setting",
    "settings set": "set_settings",
    "aprs show": "aprs_status", "aprs setup": "aprs_setup", "aprs on": "set_position_sharing",
    "aprs off": "set_position_sharing", "aprs path": "aprs_path",
    "fm status": "fm", "fm on": "fm", "fm off": "fm", "fm tune": "fm", "fm seek": "fm",
    "buttons list": "list_buttons", "buttons set": "set_button",
}
NOT_IN_MCP = {"setup", "pair", "watch", "mcp"}


def cli_commands():
    def walk(cmd, path):
        if hasattr(cmd, "commands"):
            for name, sub in cmd.commands.items():
                yield from walk(sub, [*path, name])
        else:
            yield " ".join(path)

    return set(walk(typer.main.get_command(app), []))


async def tool_names():
    return {t.name for t in await server.mcp.list_tools()}


async def test_every_cli_command_has_a_tool():
    unmapped = cli_commands() - set(CLI_TO_TOOL) - NOT_IN_MCP
    assert unmapped == set(), f"CLI commands with no MCP mapping: {unmapped}"
    missing = set(CLI_TO_TOOL.values()) - await tool_names()
    assert missing == set(), f"mapped tools that don't exist: {missing}"


async def test_write_tools_preview_by_default():
    for tool in await server.mcp.list_tools():
        if tool.annotations and tool.annotations.destructive_hint:
            props = tool.parameters["properties"]
            assert props.get("confirm", {}).get("default") is False, tool.name


async def test_preview_writes_nothing(snap, monkeypatch):
    store.save_config(store.Config(identity=store.Identity(callsign="KD9ABC"),
                                   radio=store.RadioRef(id="FAKE")))

    @asynccontextmanager
    async def fake_radio():
        yield object()

    async def fake_capture(_radio, _progress=None):
        return snap.copy_deep()

    monkeypatch.setattr(server, "_radio", fake_radio)
    monkeypatch.setattr(server.snapshot, "capture", fake_capture)
    async with Client(server.mcp) as c:
        res = await c.call_tool("set_channel", {"slot": 5, "region": 3, "name": "TRAIL 1",
                                                 "rx": 146.52})
    data = res.data
    assert [ch["description"] for ch in data["changes"]] == [
        "Region 3 slot 5: add TRAIL 1 146.5200"]
    assert data["backup"] is None and "confirm=true" in data["note"]
    assert list(store.backups_dir().glob("*.json")) == []
    assert store.read_log() == []


async def test_validate_profile_from_text():
    async with Client(server.mcp) as c:
        ok = await c.call_tool("validate_profile", {"profile_yaml": prof.example_text()})
        assert ok.data["valid"] and ok.data["regions"] == [2]
        bad = await c.call_tool("validate_profile", {
            "profile_yaml": "uvpro_profile: 1\nregions:\n  - region: 1\n    channels:\n"
                            "      - name: X\n        rx: 900\n"})
        assert not bad.data["valid"] and "receive range" in bad.data["problems"][0]


async def test_errors_carry_the_fix():
    async with Client(server.mcp) as c:
        with pytest.raises(Exception, match="uvpro setup"):
            await c.call_tool("radio_status", {})


async def test_resources():
    async with Client(server.mcp) as c:
        uris = {str(r.uri) for r in await c.list_resources()}
        assert {"uvpro://reference/profiles", "uvpro://reference/example-profile"} <= uris
