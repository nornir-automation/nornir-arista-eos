"""eAPI clients: :class:`EosClient` for synchronous code, :class:`AsyncEosClient` for asyncio code."""

from __future__ import annotations

import ssl
import uuid
from typing import TYPE_CHECKING, Any

import httpx

from nornir_arista_eos._protocol import CommandResult, OutputFormat, build_request, parse_response
from nornir_arista_eos.errors import EosConnectionError
from nornir_arista_eos.options import EosOptions

if TYPE_CHECKING:
    from collections.abc import Sequence

EAPI_PATH = "/command-api"


class _BaseClient:
    """Settings shared by both clients: endpoint, credentials, TLS and timeout."""

    def __init__(
        self,
        host: str,
        *,
        username: str,
        password: str,
        port: int | None = None,
        options: EosOptions | None = None,
    ) -> None:
        self.options = options or EosOptions()
        default_port = 443 if self.options.transport == "https" else 80
        self.url = httpx.URL(
            scheme=self.options.transport, host=host.strip("[]"), port=port or default_port, path=EAPI_PATH
        )
        self._auth = httpx.BasicAuth(username, password)

    def _client_settings(self) -> dict[str, Any]:
        return {
            "auth": self._auth,
            "verify": _tls_verify(self.options),
            "timeout": self.options.timeout,
            # Ignore HTTP(S)_PROXY and .netrc: management traffic goes straight to the device.
            "trust_env": False,
        }

    def _prepare(
        self, commands: Sequence[str], output_format: OutputFormat, *, enable: bool
    ) -> tuple[list[str], str, dict[str, Any]]:
        command_list = list(commands)
        if not command_list:
            raise ValueError("at least one command is required")
        request_id = str(uuid.uuid4())
        secret = self.options.enable_secret
        body = build_request(
            command_list,
            output_format=output_format,
            request_id=request_id,
            enable=enable,
            enable_secret=secret.get_secret_value() if secret else None,
        )
        return command_list, request_id, body

    def _check_status(self, response: httpx.Response) -> None:
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise EosConnectionError(f"{self.url.host} rejected the username or password", status_code=401)
        if not response.is_success:
            raise EosConnectionError(
                f"{self.url} returned HTTP {response.status_code}", status_code=response.status_code
            )


class EosClient(_BaseClient):
    """Run commands on one EOS device through eAPI, from synchronous code."""

    def __init__(
        self,
        host: str,
        *,
        username: str,
        password: str,
        port: int | None = None,
        options: EosOptions | None = None,
    ) -> None:
        super().__init__(host, username=username, password=password, port=port, options=options)
        self._http = httpx.Client(**self._client_settings())

    def run_commands(
        self,
        commands: Sequence[str],
        *,
        output_format: OutputFormat = "json",
        enable: bool = False,
        timeout: float | None = None,
    ) -> list[CommandResult]:
        """Run the commands in order and return one result per command.

        Args:
            commands: CLI commands, for example ``["show version"]``.
            output_format: ``json`` for structured output, ``text`` for the CLI text.
            enable: Enter privileged mode before the commands, with ``enable_secret`` if it is set.
            timeout: Time limit in seconds for this request; defaults to the ``timeout`` option.

        Raises:
            EosCommandError: EOS rejected a command. No command after it ran.
            EosConnectionError: The device could not be reached, refused the credentials or timed out.
            EosResponseError: The reply is not a valid eAPI response.
        """
        command_list, request_id, body = self._prepare(commands, output_format, enable=enable)
        try:
            response = self._http.post(self.url, json=body, timeout=timeout or self.options.timeout)
        except httpx.TimeoutException as error:
            raise EosConnectionError(f"{self.url} did not answer in time") from error
        except httpx.HTTPError as error:
            raise EosConnectionError(f"cannot reach {self.url}: {error}") from error
        self._check_status(response)
        return parse_response(
            response.content,
            commands=command_list,
            output_format=output_format,
            request_id=request_id,
            enable=enable,
        )

    def close(self) -> None:
        """Close the HTTP connections to the device. Safe to call more than once."""
        self._http.close()


class AsyncEosClient(_BaseClient):
    """Run commands on one EOS device through eAPI, from asyncio code."""

    def __init__(
        self,
        host: str,
        *,
        username: str,
        password: str,
        port: int | None = None,
        options: EosOptions | None = None,
    ) -> None:
        super().__init__(host, username=username, password=password, port=port, options=options)
        self._http = httpx.AsyncClient(**self._client_settings())

    async def run_commands(
        self,
        commands: Sequence[str],
        *,
        output_format: OutputFormat = "json",
        enable: bool = False,
        timeout: float | None = None,
    ) -> list[CommandResult]:
        """Run the commands in order and return one result per command.

        Takes the same arguments and raises the same errors as :meth:`EosClient.run_commands`.
        """
        command_list, request_id, body = self._prepare(commands, output_format, enable=enable)
        try:
            response = await self._http.post(self.url, json=body, timeout=timeout or self.options.timeout)
        except httpx.TimeoutException as error:
            raise EosConnectionError(f"{self.url} did not answer in time") from error
        except httpx.HTTPError as error:
            raise EosConnectionError(f"cannot reach {self.url}: {error}") from error
        self._check_status(response)
        return parse_response(
            response.content,
            commands=command_list,
            output_format=output_format,
            request_id=request_id,
            enable=enable,
        )

    async def aclose(self) -> None:
        """Close the HTTP connections to the device. Safe to call more than once."""
        await self._http.aclose()


def _tls_verify(options: EosOptions) -> ssl.SSLContext | bool:
    if options.transport == "http" or not options.verify:
        return False
    if options.ca_file:
        return ssl.create_default_context(cafile=options.ca_file)
    return True
