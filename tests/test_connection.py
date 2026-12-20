"""Exercise the plugin through Nornir's own host connection methods."""

from __future__ import annotations

from typing import Any

import pydantic
import pytest
import respx
from nornir.core import Nornir
from nornir.core.exceptions import ConnectionModeMismatchError
from nornir.core.inventory import ConnectionOptions, Host, Hosts, Inventory
from nornir.core.plugins.connections import CapabilityConnectionPluginRegister

from nornir_arista_eos import CONNECTION_NAME, AsyncEosClient, EosClient, EosConnection

from .conftest import EAPI_URL, eapi_reply, results


@pytest.fixture(autouse=True)
def registered_plugin():
    CapabilityConnectionPluginRegister.auto_register()
    yield
    CapabilityConnectionPluginRegister.deregister_all()


def make_nornir(**host: Any) -> Nornir:
    attributes: dict[str, Any] = {"hostname": "192.0.2.10", "username": "admin", "password": "admin", **host}
    return Nornir(inventory=Inventory(hosts=Hosts({"leaf1": Host(name="leaf1", **attributes)})))


def test_entry_point_registers_plugin():
    assert CapabilityConnectionPluginRegister.get_plugin(CONNECTION_NAME) is EosConnection


def test_sync_mode(eapi: respx.MockRouter):
    eapi.post(EAPI_URL).mock(side_effect=eapi_reply(results({"version": "4.33.1F"})))
    nr = make_nornir()
    host = nr.inventory.hosts["leaf1"]

    client = host.get_connection(CONNECTION_NAME, nr.config)
    assert isinstance(client, EosClient)
    assert host.get_connection(CONNECTION_NAME, nr.config) is client
    assert client.run_commands(["show version"])[0].output == {"version": "4.33.1F"}

    host.close_connection(CONNECTION_NAME)
    assert CONNECTION_NAME not in host.connections


@pytest.mark.anyio
async def test_asyncio_mode(eapi: respx.MockRouter):
    eapi.post(EAPI_URL).mock(side_effect=eapi_reply(results({"version": "4.33.1F"})))
    nr = make_nornir()
    host = nr.inventory.hosts["leaf1"]

    client = await host.aget_connection(CONNECTION_NAME, nr.config)
    assert isinstance(client, AsyncEosClient)
    assert (await client.run_commands(["show version"]))[0].output == {"version": "4.33.1F"}
    with pytest.raises(ConnectionModeMismatchError):
        host.get_connection(CONNECTION_NAME, nr.config)

    await host.aclose_connection(CONNECTION_NAME)
    assert CONNECTION_NAME not in host.connections


def test_connection_options_override_host():
    nr = make_nornir(
        port=22,
        connection_options={CONNECTION_NAME: ConnectionOptions(port=8443, extras={"verify": False, "timeout": 5})},
    )
    host = nr.inventory.hosts["leaf1"]
    client = host.get_connection(CONNECTION_NAME, nr.config)
    assert str(client.url) == "https://192.0.2.10:8443/command-api"
    assert client.options.timeout == 5
    host.close_connection(CONNECTION_NAME)


def test_unknown_option_is_rejected():
    nr = make_nornir(connection_options={CONNECTION_NAME: ConnectionOptions(extras={"verfiy": False})})
    with pytest.raises(pydantic.ValidationError, match="verfiy"):
        nr.inventory.hosts["leaf1"].get_connection(CONNECTION_NAME, nr.config)


@pytest.mark.parametrize(
    ("host", "message"),
    [({"hostname": None}, "requires a hostname"), ({"password": None}, "requires a username and a password")],
)
def test_missing_host_attributes(host: dict, message: str):
    nr = make_nornir(**host)
    with pytest.raises(ValueError, match=message):
        nr.inventory.hosts["leaf1"].get_connection(CONNECTION_NAME, nr.config)


@pytest.mark.anyio
async def test_close_is_idempotent():
    plugin = EosConnection()
    assert plugin.get_capabilities() == frozenset({"sync", "asyncio"})
    plugin.close()
    await plugin.aclose()
    await plugin.aopen("192.0.2.10", "admin", "admin", None, None)
    await plugin.aclose()
    await plugin.aclose()
    assert plugin.connection is None
