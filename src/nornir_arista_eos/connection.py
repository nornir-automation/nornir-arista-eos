from __future__ import annotations

import asyncio
from threading import Lock
from typing import TYPE_CHECKING, Any

from nornir_arista_eos._operation_state import OperationState
from nornir_arista_eos.client import AsyncEosClient, EosClient
from nornir_arista_eos.options import EosOptions

if TYPE_CHECKING:
    from nornir.core.configuration import Config
    from nornir.core.plugins.connections import ConnectionCapability

CONNECTION_NAME = "arista_eos"


class EosConnection:
    """Nornir connection plugin for Arista EOS over eAPI.

    The plugin declares both Nornir connection modes. Nornir binds each open connection
    to the mode that opened it:

    - ``host.get_connection("arista_eos", config)`` returns an :class:`EosClient`.
    - ``await host.aget_connection("arista_eos", config)`` returns an :class:`AsyncEosClient`.

    Opening a connection sends nothing to the device: eAPI is stateless HTTP, so the
    client connects on the first request and reuses the HTTP connection afterwards.
    """

    def __init__(self) -> None:
        self._client: EosClient | AsyncEosClient | None = None
        self._operation_state = OperationState()
        self._operation_lock = Lock()
        self._async_operation_lock = asyncio.Lock()

    def get_capabilities(self) -> frozenset[ConnectionCapability]:
        """Declare that the connection can be opened from synchronous and from asyncio tasks."""
        return frozenset({"sync", "asyncio"})

    @property
    def connection(self) -> EosClient | AsyncEosClient | None:
        """The client created by the last open, or ``None`` when the connection is closed."""
        return self._client

    def open(  # noqa: PLR0913, PLR0917 - signature set by the Nornir connection contract
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        """Create the synchronous client for the host."""
        self._client = EosClient(**_client_arguments(hostname, username, password, port, extras))

    def close(self) -> None:
        """Close the synchronous client. Safe to call more than once."""
        client, self._client = self._client, None
        self._operation_state = OperationState()
        if isinstance(client, EosClient):
            client.close()

    async def aopen(  # noqa: PLR0913, PLR0917 - signature set by the Nornir connection contract
        self,
        hostname: str | None,
        username: str | None,
        password: str | None,
        port: int | None,
        platform: str | None,
        extras: dict[str, Any] | None = None,
        configuration: Config | None = None,
    ) -> None:
        """Create the asyncio client for the host."""
        arguments = _client_arguments(hostname, username, password, port, extras)
        # Creating the client loads CA certificates from disk; keep that off the event loop.
        self._client = await asyncio.to_thread(AsyncEosClient, **arguments)

    async def aclose(self) -> None:
        """Close the asyncio client. Safe to call more than once."""
        client, self._client = self._client, None
        self._operation_state = OperationState()
        if isinstance(client, AsyncEosClient):
            await client.aclose()


def _client_arguments(
    hostname: str | None,
    username: str | None,
    password: str | None,
    port: int | None,
    extras: dict[str, Any] | None,
) -> dict[str, Any]:
    if not hostname:
        raise ValueError(f"the {CONNECTION_NAME} connection requires a hostname")
    if username is None or password is None:
        raise ValueError(f"the {CONNECTION_NAME} connection to {hostname} requires a username and a password")
    return {
        "host": hostname,
        "username": username,
        "password": password,
        "port": port,
        "options": EosOptions.model_validate(extras or {}),
    }
