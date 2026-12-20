from __future__ import annotations

import json
import ssl

import certifi
import httpx
import pytest
import respx

from nornir_arista_eos import AsyncEosClient, EosClient, EosConnectionError, EosOptions
from nornir_arista_eos.client import _tls_verify

from .conftest import EAPI_URL, eapi_reply, results


def make_client(**options: object) -> EosClient:
    return EosClient("192.0.2.10", username="admin", password="admin", options=EosOptions.model_validate(options))


def make_async_client(**options: object) -> AsyncEosClient:
    return AsyncEosClient("192.0.2.10", username="admin", password="admin", options=EosOptions.model_validate(options))


class TestEndpoint:
    @pytest.mark.parametrize(
        ("host", "port", "options", "url"),
        [
            ("192.0.2.10", None, {}, "https://192.0.2.10/command-api"),
            ("192.0.2.10", 8443, {}, "https://192.0.2.10:8443/command-api"),
            ("192.0.2.10", None, {"transport": "http"}, "http://192.0.2.10/command-api"),
            ("2001:db8::1", None, {}, "https://[2001:db8::1]/command-api"),
            ("[2001:db8::1]", 443, {}, "https://[2001:db8::1]/command-api"),
        ],
    )
    def test_url(self, host: str, port: int | None, options: dict, url: str):
        client = EosClient(host, username="u", password="p", port=port, options=EosOptions.model_validate(options))
        assert str(client.url) == url
        client.close()

    def test_tls_verify(self):
        assert _tls_verify(EosOptions()) is True
        assert _tls_verify(EosOptions(verify=False)) is False
        assert _tls_verify(EosOptions(transport="http")) is False
        assert isinstance(_tls_verify(EosOptions(ca_file=certifi.where())), ssl.SSLContext)


class TestSyncClient:
    def test_run_commands(self, eapi: respx.MockRouter):
        route = eapi.post(EAPI_URL).mock(side_effect=eapi_reply(results({"version": "4.33.1F"})))
        client = make_client()
        [result] = client.run_commands(["show version"])
        client.close()

        assert result.output == {"version": "4.33.1F"}
        request = route.calls.last.request
        assert request.headers["authorization"] == httpx.BasicAuth("admin", "admin")._auth_header
        assert json.loads(request.content)["params"]["cmds"] == ["show version"]

    def test_enable_uses_secret(self, eapi: respx.MockRouter):
        route = eapi.post(EAPI_URL).mock(side_effect=eapi_reply(results({"output": "! config\n"})))
        client = make_client(enable_secret="s3cret")
        [result] = client.run_commands(["show running-config"], output_format="text", enable=True)
        client.close()

        assert result.output == "! config\n"
        cmds = json.loads(route.calls.last.request.content)["params"]["cmds"]
        assert cmds == [{"cmd": "enable", "input": "s3cret"}, "show running-config"]

    def test_requires_a_command(self):
        client = make_client()
        with pytest.raises(ValueError, match="at least one command"):
            client.run_commands([])
        client.close()

    @pytest.mark.parametrize(("status", "message"), [(401, "rejected the username"), (500, "returned HTTP 500")])
    def test_http_errors(self, eapi: respx.MockRouter, status: int, message: str):
        eapi.post(EAPI_URL).mock(return_value=httpx.Response(status))
        client = make_client()
        with pytest.raises(EosConnectionError, match=message) as info:
            client.run_commands(["show version"])
        assert info.value.status_code == status
        client.close()

    @pytest.mark.parametrize(
        ("error", "message"),
        [(httpx.ReadTimeout("slow"), "did not answer in time"), (httpx.ConnectError("refused"), "cannot reach")],
    )
    def test_transport_errors(self, eapi: respx.MockRouter, error: Exception, message: str):
        eapi.post(EAPI_URL).mock(side_effect=error)
        client = make_client()
        with pytest.raises(EosConnectionError, match=message):
            client.run_commands(["show version"])
        client.close()

    def test_close_twice(self):
        client = make_client()
        client.close()
        client.close()


@pytest.mark.anyio
class TestAsyncClient:
    async def test_run_commands(self, eapi: respx.MockRouter):
        eapi.post(EAPI_URL).mock(side_effect=eapi_reply(results({"version": "4.33.1F"}, {"hostname": "leaf1"})))
        client = make_async_client()
        out = await client.run_commands(["show version", "show hostname"])
        await client.aclose()
        assert [r.output for r in out] == [{"version": "4.33.1F"}, {"hostname": "leaf1"}]

    async def test_http_error(self, eapi: respx.MockRouter):
        eapi.post(EAPI_URL).mock(return_value=httpx.Response(401))
        client = make_async_client()
        with pytest.raises(EosConnectionError, match="rejected the username"):
            await client.run_commands(["show version"])
        await client.aclose()

    @pytest.mark.parametrize(
        ("error", "message"),
        [(httpx.ReadTimeout("slow"), "did not answer in time"), (httpx.ConnectError("refused"), "cannot reach")],
    )
    async def test_transport_errors(self, eapi: respx.MockRouter, error: Exception, message: str):
        eapi.post(EAPI_URL).mock(side_effect=error)
        client = make_async_client()
        with pytest.raises(EosConnectionError, match=message):
            await client.run_commands(["show version"])
        await client.aclose()

    async def test_close_twice(self):
        client = make_async_client()
        await client.aclose()
        await client.aclose()
