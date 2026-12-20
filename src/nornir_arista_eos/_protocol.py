"""Build eAPI JSON-RPC requests and read their replies, without any network I/O.

The synchronous and asyncio clients share this module, so both modes encode requests
and report errors the same way.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from nornir_arista_eos.errors import EosCommandError, EosResponseError

OutputFormat = Literal["json", "text"]


class CommandResult(BaseModel):
    """Output of one command.

    Attributes:
        command: The command, as the caller passed it.
        output_format: ``json`` when ``output`` holds the structured reply, ``text`` when it holds CLI text.
        output: A dictionary for ``json``, a string for ``text``.
    """

    model_config = ConfigDict(frozen=True)

    command: str
    output_format: OutputFormat
    output: Any


def build_request(
    commands: list[str],
    *,
    output_format: OutputFormat,
    request_id: str,
    enable: bool,
    enable_secret: str | None,
) -> dict[str, Any]:
    """Return the JSON-RPC body of an eAPI ``runCmds`` request."""
    cmds: list[str | dict[str, str]] = list(commands)
    if enable:
        cmds.insert(0, {"cmd": "enable", "input": enable_secret} if enable_secret else "enable")
    return {
        "jsonrpc": "2.0",
        "method": "runCmds",
        "params": {"version": 1, "cmds": cmds, "format": output_format},
        "id": request_id,
    }


def parse_response(
    body: bytes,
    *,
    commands: list[str],
    output_format: OutputFormat,
    request_id: str,
    enable: bool,
) -> list[CommandResult]:
    """Return one result per command of the request.

    Raises:
        EosCommandError: EOS rejected a command.
        EosResponseError: The reply is not a JSON-RPC response to this request.
    """
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise EosResponseError("eAPI reply is not valid JSON") from error
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        raise EosResponseError("eAPI reply is not a JSON-RPC 2.0 message")
    if payload.get("id") != request_id:
        raise EosResponseError(f"eAPI reply id {payload.get('id')!r} does not match request id {request_id!r}")

    offset = 1 if enable else 0
    if "error" in payload:
        raise _command_error(payload["error"], commands=commands, offset=offset)

    entries = payload.get("result")
    if not isinstance(entries, list) or len(entries) != len(commands) + offset:
        raise EosResponseError("eAPI reply does not hold one result per command")

    results = []
    for command, entry in zip(commands, entries[offset:], strict=True):
        output = entry
        if output_format == "text":
            output = entry.get("output") if isinstance(entry, dict) else None
            if not isinstance(output, str):
                raise EosResponseError(f"eAPI reply holds no text output for command {command!r}")
        results.append(CommandResult(command=command, output_format=output_format, output=output))
    return results


def _command_error(error: Any, *, commands: list[str], offset: int) -> EosCommandError | EosResponseError:  # noqa: ANN401
    """Turn a JSON-RPC error object into an exception that names the rejected command."""
    if not isinstance(error, dict) or not isinstance(error.get("code"), int):
        return EosResponseError("eAPI reply holds an invalid JSON-RPC error object")

    message = str(error.get("message", "unknown error"))
    raw_data = error.get("data")
    data: list[Any] = raw_data if isinstance(raw_data, list) else []
    failed_command: str | None = None
    errors: list[str] = []
    outputs: list[Any] = []
    # EOS returns the output of every command that ran, followed by the failed command's errors.
    for index, entry in enumerate(data):
        if isinstance(entry, dict) and "errors" in entry:
            errors = [str(item) for item in entry.get("errors") or []]
            command_index = index - offset
            failed_command = "enable" if command_index < 0 else _get(commands, command_index)
            break
        if index >= offset:
            outputs.append(entry)

    return EosCommandError(
        f"EOS error {error['code']}: {message}",
        code=error["code"],
        commands=commands,
        failed_command=failed_command,
        errors=errors,
        outputs=outputs,
    )


def _get(commands: list[str], index: int) -> str | None:
    return commands[index] if index < len(commands) else None
