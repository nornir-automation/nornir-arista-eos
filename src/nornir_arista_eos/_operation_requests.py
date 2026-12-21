"""Run shared Operations workflows against either eAPI client."""

from __future__ import annotations

from asyncio import CancelledError
from contextlib import closing
from dataclasses import dataclass
from threading import Lock
from typing import TYPE_CHECKING, TypeVar, cast

from pydantic import ValidationError

from nornir_arista_eos.client import AsyncEosClient, EosClient
from nornir_arista_eos.connection import EosConnection
from nornir_arista_eos.errors import EosCommandError, EosError, EosResponseError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from nornir.core.task import Task

    from nornir_arista_eos._protocol import CommandResult, OutputFormat

_Output = TypeVar("_Output")
UNCONVERTED_COMMAND = 1003
_SYNC_OPEN_LOCK = Lock()


@dataclass(frozen=True)
class Request:
    """One eAPI request yielded by a workflow."""

    commands: list[str]
    output_format: OutputFormat = "json"
    timeout: float | None = None


def run(
    task: Task,
    connection: str,
    workflow: Callable[[EosConnection], Generator[Request, list[CommandResult], _Output]],
) -> _Output:
    """Open and use the registered connection in synchronous mode."""
    # Nornir serializes asyncio opens. Sync get_connection can open twice if
    # another run starts a task on the same host before the first open finishes.
    with _SYNC_OPEN_LOCK:
        client = task.host.get_connection(connection, task.nornir.config)
        plugin = task.host.connections[connection]
    if not isinstance(plugin, EosConnection) or not isinstance(client, EosClient):
        raise ValueError(f"{connection!r} must use the synchronous EOS connection plugin")
    with plugin._operation_lock, closing(workflow(plugin)) as steps:
        try:
            request = next(steps)
            while True:
                try:
                    reply = client.run_commands(
                        request.commands, enable=True, output_format=request.output_format, timeout=request.timeout
                    )
                except EosError as error:
                    request = steps.throw(error)
                else:
                    request = steps.send(reply)
        except StopIteration as finished:
            return cast("_Output", finished.value)
        except EosCommandError as error:
            error.args = (device_message(error),)
            raise
        except (AttributeError, KeyError, TypeError, ValidationError) as error:
            raise EosResponseError(f"unexpected EOS output: {error}") from error


async def arun(
    task: Task,
    connection: str,
    workflow: Callable[[EosConnection], Generator[Request, list[CommandResult], _Output]],
) -> _Output:
    """Open and use the registered connection in asyncio mode."""
    client = await task.host.aget_connection(connection, task.nornir.config)
    plugin = task.host.connections[connection]
    if not isinstance(plugin, EosConnection) or not isinstance(client, AsyncEosClient):
        raise ValueError(f"{connection!r} must use the asyncio EOS connection plugin")
    async with plugin._async_operation_lock:
        steps = workflow(plugin)
        try:
            request = next(steps)
            while True:
                try:
                    reply = await client.run_commands(
                        request.commands, enable=True, output_format=request.output_format, timeout=request.timeout
                    )
                except (EosError, CancelledError) as error:
                    request = steps.throw(error)
                else:
                    request = steps.send(reply)
        except StopIteration as finished:
            return cast("_Output", finished.value)
        except EosCommandError as error:
            error.args = (device_message(error),)
            raise
        except (AttributeError, KeyError, TypeError, ValidationError) as error:
            raise EosResponseError(f"unexpected EOS output: {error}") from error
        finally:
            steps.close()


def device_message(error: EosError) -> str:
    """Include the device's explanation and the failed command when available."""
    if isinstance(error, EosCommandError) and error.errors:
        return "\n".join([str(error), *error.errors])
    return str(error)
