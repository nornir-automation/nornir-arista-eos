"""nornir-operations tasks for Arista EOS.

Synchronous task names match their operations. Asyncio tasks have an ``a``
prefix. Entry points register both for platform ``eos`` and connection
``arista_eos``. Use :func:`register_operations` for another platform or
connection name.
"""

from __future__ import annotations

from functools import partial, update_wrapper
from threading import Lock
from typing import TYPE_CHECKING, Literal

from nornir.core.exceptions import OperationAlreadyRegisteredError, OperationNotRegisteredError
from nornir.core.operations import OperationRegistry
from nornir.core.task import Result

# Keep the optional dependency check before importing the task implementations.
try:
    import nornir_operations  # noqa: F401
except ModuleNotFoundError as error:
    if error.name != "nornir_operations":
        raise
    raise ImportError("EOS Operations require the nornir-arista-eos[operations] extra") from error

from nornir_arista_eos import _config_operations as _cfg
from nornir_arista_eos import _diagnostics as _diag
from nornir_arista_eos import _getter_operations as _get
from nornir_arista_eos._operation_requests import arun, run
from nornir_arista_eos.connection import CONNECTION_NAME

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from nornir.core.task import Task
    from nornir_operations.config import (
        CommitConfigInput,
        CommitConfigOutput,
        ConfigureInput,
        ConfigureOutput,
        ConfirmCommitInput,
        ConfirmCommitOutput,
        DiffConfigInput,
        DiffConfigOutput,
        DiscardConfigInput,
        DiscardConfigOutput,
        GetCommitStatusInput,
        GetCommitStatusOutput,
        LoadConfigInput,
        LoadConfigOutput,
        RollbackConfigInput,
        RollbackConfigOutput,
    )
    from nornir_operations.diagnostics import (
        PingInput,
        PingOutput,
        TracerouteInput,
        TracerouteOutput,
    )
    from nornir_operations.getters import (
        GetBgpNeighborsInput,
        GetBgpNeighborsOutput,
        GetConfigInput,
        GetConfigOutput,
        GetEnvironmentInput,
        GetEnvironmentOutput,
        GetFactsInput,
        GetFactsOutput,
        GetInterfacesInput,
        GetInterfacesOutput,
        GetLldpNeighborsInput,
        GetLldpNeighborsOutput,
    )


def load_config(task: Task, params: LoadConfigInput, *, connection: str = CONNECTION_NAME) -> LoadConfigOutput:
    """Load a candidate into an EOS session."""
    return run(task, connection, lambda plugin: _cfg.load(plugin._operation_state, params))


async def aload_config(task: Task, params: LoadConfigInput, *, connection: str = CONNECTION_NAME) -> LoadConfigOutput:
    """Load a candidate into an EOS session."""
    return await arun(task, connection, lambda plugin: _cfg.load(plugin._operation_state, params))


def diff_config(task: Task, params: DiffConfigInput, *, connection: str = CONNECTION_NAME) -> Result[DiffConfigOutput]:
    """Compare the candidate with the running configuration."""
    output = run(task, connection, lambda plugin: _cfg.diff(plugin._operation_state))
    return Result(task.host, result=output, diff=output.device_diff)


async def adiff_config(
    task: Task, params: DiffConfigInput, *, connection: str = CONNECTION_NAME
) -> Result[DiffConfigOutput]:
    """Compare the candidate with the running configuration."""
    output = await arun(task, connection, lambda plugin: _cfg.diff(plugin._operation_state))
    return Result(task.host, result=output, diff=output.device_diff)


def discard_config(task: Task, params: DiscardConfigInput, *, connection: str = CONNECTION_NAME) -> DiscardConfigOutput:
    """Discard the candidate."""
    return run(task, connection, lambda plugin: _cfg.discard(plugin._operation_state))


async def adiscard_config(
    task: Task, params: DiscardConfigInput, *, connection: str = CONNECTION_NAME
) -> DiscardConfigOutput:
    """Discard the candidate."""
    return await arun(task, connection, lambda plugin: _cfg.discard(plugin._operation_state))


def commit_config(
    task: Task, params: CommitConfigInput, *, connection: str = CONNECTION_NAME
) -> Result[CommitConfigOutput]:
    """Checkpoint the running configuration and commit the candidate."""
    output = run(task, connection, lambda plugin: _cfg.commit(plugin._operation_state, params))
    return Result(task.host, result=output, changed=True)


async def acommit_config(
    task: Task, params: CommitConfigInput, *, connection: str = CONNECTION_NAME
) -> Result[CommitConfigOutput]:
    """Checkpoint the running configuration and commit the candidate."""
    output = await arun(task, connection, lambda plugin: _cfg.commit(plugin._operation_state, params))
    return Result(task.host, result=output, changed=True)


def confirm_commit(task: Task, params: ConfirmCommitInput, *, connection: str = CONNECTION_NAME) -> ConfirmCommitOutput:
    """Confirm the timed commit."""
    return run(task, connection, lambda plugin: _cfg.confirm(plugin._operation_state))


async def aconfirm_commit(
    task: Task, params: ConfirmCommitInput, *, connection: str = CONNECTION_NAME
) -> ConfirmCommitOutput:
    """Confirm the timed commit."""
    return await arun(task, connection, lambda plugin: _cfg.confirm(plugin._operation_state))


def rollback_config(
    task: Task, params: RollbackConfigInput, *, connection: str = CONNECTION_NAME
) -> Result[RollbackConfigOutput]:
    """Abort a timed commit or roll back to the last checkpoint."""
    output = run(task, connection, lambda plugin: _cfg.rollback(plugin._operation_state))
    return Result(task.host, result=output, changed=True)


async def arollback_config(
    task: Task, params: RollbackConfigInput, *, connection: str = CONNECTION_NAME
) -> Result[RollbackConfigOutput]:
    """Abort a timed commit or roll back to the last checkpoint."""
    output = await arun(task, connection, lambda plugin: _cfg.rollback(plugin._operation_state))
    return Result(task.host, result=output, changed=True)


def get_commit_status(
    task: Task, params: GetCommitStatusInput, *, connection: str = CONNECTION_NAME
) -> GetCommitStatusOutput:
    """Read the pending commit and its remaining time."""
    return run(task, connection, lambda plugin: _cfg.status(plugin._operation_state))


async def aget_commit_status(
    task: Task, params: GetCommitStatusInput, *, connection: str = CONNECTION_NAME
) -> GetCommitStatusOutput:
    """Read the pending commit and its remaining time."""
    return await arun(task, connection, lambda plugin: _cfg.status(plugin._operation_state))


def configure(task: Task, params: ConfigureInput, *, connection: str = CONNECTION_NAME) -> Result[ConfigureOutput]:
    """Stage, diff, and commit or discard a configuration."""
    output = run(
        task, connection, lambda plugin: _cfg.configure(plugin._operation_state, params, dry_run=task.is_dry_run())
    )
    return Result(task.host, result=output, changed=output.diff.changed, diff=output.diff.device_diff)


async def aconfigure(
    task: Task, params: ConfigureInput, *, connection: str = CONNECTION_NAME
) -> Result[ConfigureOutput]:
    """Stage, diff, and commit or discard a configuration."""
    output = await arun(
        task, connection, lambda plugin: _cfg.configure(plugin._operation_state, params, dry_run=task.is_dry_run())
    )
    return Result(task.host, result=output, changed=output.diff.changed, diff=output.diff.device_diff)


def get_config(task: Task, params: GetConfigInput, *, connection: str = CONNECTION_NAME) -> GetConfigOutput:
    """Read the running, startup, or candidate configuration."""
    return run(task, connection, lambda plugin: _get.config(plugin._operation_state, params))


async def aget_config(task: Task, params: GetConfigInput, *, connection: str = CONNECTION_NAME) -> GetConfigOutput:
    """Read the running, startup, or candidate configuration."""
    return await arun(task, connection, lambda plugin: _get.config(plugin._operation_state, params))


def get_facts(task: Task, params: GetFactsInput, *, connection: str = CONNECTION_NAME) -> GetFactsOutput:
    """Read device facts."""
    return run(task, connection, lambda _: _get.facts())


async def aget_facts(task: Task, params: GetFactsInput, *, connection: str = CONNECTION_NAME) -> GetFactsOutput:
    """Read device facts."""
    return await arun(task, connection, lambda _: _get.facts())


def get_interfaces(task: Task, params: GetInterfacesInput, *, connection: str = CONNECTION_NAME) -> GetInterfacesOutput:
    """Read interface status and properties."""
    return run(task, connection, lambda _: _get.interfaces())


async def aget_interfaces(
    task: Task, params: GetInterfacesInput, *, connection: str = CONNECTION_NAME
) -> GetInterfacesOutput:
    """Read interface status and properties."""
    return await arun(task, connection, lambda _: _get.interfaces())


def get_lldp_neighbors(
    task: Task, params: GetLldpNeighborsInput, *, connection: str = CONNECTION_NAME
) -> GetLldpNeighborsOutput:
    """Read LLDP neighbor details."""
    return run(task, connection, lambda _: _get.lldp(params.interface))


async def aget_lldp_neighbors(
    task: Task, params: GetLldpNeighborsInput, *, connection: str = CONNECTION_NAME
) -> GetLldpNeighborsOutput:
    """Read LLDP neighbor details."""
    return await arun(task, connection, lambda _: _get.lldp(params.interface))


def get_environment(
    task: Task, params: GetEnvironmentInput, *, connection: str = CONNECTION_NAME
) -> GetEnvironmentOutput:
    """Read system environment information."""
    return run(task, connection, lambda _: _get.environment())


async def aget_environment(
    task: Task, params: GetEnvironmentInput, *, connection: str = CONNECTION_NAME
) -> GetEnvironmentOutput:
    """Read system environment information."""
    return await arun(task, connection, lambda _: _get.environment())


def get_bgp_neighbors(
    task: Task, params: GetBgpNeighborsInput, *, connection: str = CONNECTION_NAME
) -> GetBgpNeighborsOutput:
    """Read BGP neighbors and per-family prefix counts."""
    return run(task, connection, lambda _: _get.bgp(params.vrf))


async def aget_bgp_neighbors(
    task: Task, params: GetBgpNeighborsInput, *, connection: str = CONNECTION_NAME
) -> GetBgpNeighborsOutput:
    """Read BGP neighbors and per-family prefix counts."""
    return await arun(task, connection, lambda _: _get.bgp(params.vrf))


def ping(task: Task, params: PingInput, *, connection: str = CONNECTION_NAME) -> PingOutput:
    """Send ICMP echo probes from the device."""
    return run(task, connection, lambda _: _diag.ping(params))


async def aping(task: Task, params: PingInput, *, connection: str = CONNECTION_NAME) -> PingOutput:
    """Send ICMP echo probes from the device."""
    return await arun(task, connection, lambda _: _diag.ping(params))


def traceroute(task: Task, params: TracerouteInput, *, connection: str = CONNECTION_NAME) -> TracerouteOutput:
    """Trace a destination from the device."""
    return run(task, connection, lambda _: _diag.traceroute(params))


async def atraceroute(task: Task, params: TracerouteInput, *, connection: str = CONNECTION_NAME) -> TracerouteOutput:
    """Trace a destination from the device."""
    return await arun(task, connection, lambda _: _diag.traceroute(params))


_TASKS: dict[str, tuple[Callable[..., object], Callable[..., object]]] = {
    "load_config": (load_config, aload_config),
    "diff_config": (diff_config, adiff_config),
    "discard_config": (discard_config, adiscard_config),
    "commit_config": (commit_config, acommit_config),
    "confirm_commit": (confirm_commit, aconfirm_commit),
    "rollback_config": (rollback_config, arollback_config),
    "get_commit_status": (get_commit_status, aget_commit_status),
    "configure": (configure, aconfigure),
    "get_config": (get_config, aget_config),
    "get_facts": (get_facts, aget_facts),
    "get_interfaces": (get_interfaces, aget_interfaces),
    "get_lldp_neighbors": (get_lldp_neighbors, aget_lldp_neighbors),
    "get_environment": (get_environment, aget_environment),
    "get_bgp_neighbors": (get_bgp_neighbors, aget_bgp_neighbors),
    "ping": (ping, aping),
    "traceroute": (traceroute, atraceroute),
}
_REGISTRATION_LOCK = Lock()


def register_operations(
    *,
    mode: Literal["sync", "async"],
    platform: str = "eos",
    connection: str = CONNECTION_NAME,
    operations: Iterable[str] | None = None,
    replace: bool = False,
) -> None:
    """Register EOS tasks with Nornir for one run mode.

    Entry points already register both modes for platform ``eos`` and connection
    ``arista_eos``. Call this for another platform or connection name, once per mode.

    Args:
        mode: Register synchronous (``"sync"``) or asyncio (``"async"``) tasks.
        platform: Inventory platform name that selects these tasks.
        connection: Registered name of the EOS connection plugin.
        operations: Operation names to register. All 16 are registered by default.
        replace: Replace tasks already registered for the selected keys in this mode.

    Raises:
        ValueError: A mode, platform, connection, or operation name is invalid.
        OperationAlreadyRegisteredError: A selected key has a different task and replace is false.
    """
    if mode not in ("sync", "async"):
        raise ValueError(f"mode must be 'sync' or 'async', got {mode!r}")
    if not isinstance(platform, str) or not platform or not isinstance(connection, str) or not connection:
        raise ValueError("platform and connection must be non-empty strings")
    if isinstance(operations, str):
        operations = (operations,)
    selected = _TASKS if operations is None else operations
    tasks = {}
    for name in selected:
        if not isinstance(name, str) or name not in _TASKS:
            raise ValueError(f"unknown EOS operation: {name!r}")
        tasks[name] = _TASKS[name][mode == "async"]

    with _REGISTRATION_LOCK:
        if not replace:
            tasks = {
                name: task
                for name, task in tasks.items()
                if not _already_registered(name, platform, connection, mode, task)
            }
        for name, task in tasks.items():
            bound = (
                task if connection == CONNECTION_NAME else update_wrapper(partial(task, connection=connection), task)
            )
            OperationRegistry.register(
                operation=name, platform=platform, connection=connection, task=bound, replace=replace
            )


def _already_registered(
    name: str, platform: str, connection: str, mode: Literal["sync", "async"], task: Callable[..., object]
) -> bool:
    try:
        existing = OperationRegistry.get(name, platform, connection, kind=mode)
    except OperationNotRegisteredError:
        return False
    if existing.task is task or (
        isinstance(existing.task, partial)
        and existing.task.func is task
        and not existing.task.args
        and existing.task.keywords == {"connection": connection}
    ):
        return True
    source = f"{__name__}.{getattr(task, '__qualname__', type(task).__name__)}"
    raise OperationAlreadyRegisteredError(name, f"{name}.{platform}.{connection}", str(existing.source), source)
