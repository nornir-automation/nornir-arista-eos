from __future__ import annotations

from typing import Any


class EosError(Exception):
    """Base class for every error raised by this package."""


class EosConnectionError(EosError):
    """The device could not be reached, refused the request, or did not answer in time."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class EosResponseError(EosError):
    """The device answered, but the reply is not a valid eAPI JSON-RPC response."""


class EosCommandError(EosError):
    """EOS rejected one of the commands in a request.

    eAPI runs the commands of a request in order and stops at the first failure.

    Attributes:
        code: JSON-RPC error code returned by EOS, for example 1002 for an invalid command.
        commands: Commands of the request, as the caller passed them.
        failed_command: The command that EOS rejected, when the reply identifies it.
        errors: Error messages EOS returned for the rejected command.
        outputs: Raw output of the commands that ran before the failure.
    """

    def __init__(  # noqa: PLR0913 - every argument after message is keyword-only
        self,
        message: str,
        *,
        code: int,
        commands: list[str],
        failed_command: str | None = None,
        errors: list[str] | None = None,
        outputs: list[Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.commands = commands
        self.failed_command = failed_command
        self.errors = errors or []
        self.outputs = outputs or []
