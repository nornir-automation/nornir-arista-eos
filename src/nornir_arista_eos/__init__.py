"""Nornir connection plugin for Arista EOS over eAPI."""

from nornir_arista_eos._protocol import CommandResult, OutputFormat
from nornir_arista_eos.client import AsyncEosClient, EosClient
from nornir_arista_eos.connection import CONNECTION_NAME, EosConnection
from nornir_arista_eos.errors import EosCommandError, EosConnectionError, EosError, EosResponseError
from nornir_arista_eos.options import EosOptions

__all__ = [
    "CONNECTION_NAME",
    "AsyncEosClient",
    "CommandResult",
    "EosClient",
    "EosCommandError",
    "EosConnection",
    "EosConnectionError",
    "EosError",
    "EosOptions",
    "EosResponseError",
    "OutputFormat",
]
