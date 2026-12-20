from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import respx

EAPI_URL = "https://192.0.2.10/command-api"

Reply = Callable[[dict[str, Any]], dict[str, Any]]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def eapi() -> Iterator[respx.MockRouter]:
    """Intercept every HTTP request made through httpx; a test adds the routes it expects."""
    with respx.mock(assert_all_called=False) as router:
        yield router


def eapi_reply(reply: Reply) -> Callable[[httpx.Request], httpx.Response]:
    """Answer an eAPI request with ``reply(request_body)``, adding the JSON-RPC envelope."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], **reply(body)})

    return handler


def results(*outputs: Any) -> Reply:
    """Reply with one result per command, skipping the ``enable`` command if the request has one."""

    def reply(body: dict[str, Any]) -> dict[str, Any]:
        has_enable = body["params"]["cmds"][:1] in (["enable"], [{"cmd": "enable", "input": "s3cret"}])
        return {"result": [{}] * has_enable + list(outputs)}

    return reply
