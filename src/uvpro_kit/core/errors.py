"""Errors the core raises. Each carries the CLI exit code it maps to.

Exit codes: 0 ok, 1 user error, 2 command-line usage error (from Typer), 3 radio error,
4 partial write.
"""

from __future__ import annotations


class KitError(Exception):
    exit_code = 1

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint


class UserError(KitError):
    """Bad input: invalid value, bad file, missing setup, cancelled."""

    exit_code = 1


class RadioError(KitError):
    """The radio could not be reached or refused a command."""

    exit_code = 3


class PartialWriteError(KitError):
    """A write stopped part way. `written` lists what made it to the radio."""

    exit_code = 4

    def __init__(self, message: str, written: list[str], backup: str | None):
        hint = f"Restore with: uvpro backup restore {backup}" if backup else None
        super().__init__(message, hint)
        self.written = written
        self.backup = backup
