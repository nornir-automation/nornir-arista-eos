"""Build EOS diagnostic commands and parse their native text output."""

from __future__ import annotations

import re
from ipaddress import ip_address
from typing import TYPE_CHECKING

from nornir_operations.diagnostics import PingOutput, PingReply, TracerouteHop, TracerouteOutput, TracerouteProbe
from nornir_operations.exceptions import DiagnosticCommandError, UnsupportedInput

from nornir_arista_eos._operation_requests import Request, device_message
from nornir_arista_eos.errors import EosCommandError

if TYPE_CHECKING:
    from nornir_operations.diagnostics import PingInput, TracerouteInput

    from nornir_arista_eos._config_operations import Workflow

# cEOS exposes these native settings without CLI switches for changing them.
PING_TTL = 64
TRACE_TTL = 30
TRACE_TIMEOUT = 5
PING_MAX_COUNT = 2_147_483_647
PING_MAX_TIMEOUT = 3600
PING_MIN_SIZE = 36
PING_MAX_SIZE = 18024

CLI_TOKEN = re.compile(r"[A-Za-z0-9_:][A-Za-z0-9_.:/%+-]*")
PING_STATS = re.compile(
    r"^(\d+) packets transmitted, (\d+)(?: packets)? received,"
    r"(?: \+\d+ (?:errors|duplicates),)* [\d.]+% packet loss[^\n]*$",
    re.MULTILINE,
)
PING_TIMING = re.compile(
    r"^(?:rtt|round-trip) min/avg/max/(?:mdev|stddev) = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms",
    re.MULTILINE,
)
PING_REPLY = re.compile(
    r"^\d+ bytes from (.+?):\s+icmp_seq[= ](\d+)\b[^\n]*?time[=<]([\d.]+)\s*ms",
    re.MULTILINE,
)
HOP = re.compile(r"^\s*(\d+)\s+(\S.*)$")
PROBE = re.compile(
    r"(?P<lost>\*)|(?P<rtt>\d+(?:\.\d+)?)\s+ms|(?P<host>[^\s()]+)\s+\((?P<address>[^)]+)\)|"
    r"(?P<token>\S+)"
)


def _token(operation: str, field: str, value: str) -> str:
    if not CLI_TOKEN.fullmatch(value):
        raise UnsupportedInput(operation=operation, field=field, reason="expected one EOS CLI argument")
    return value


def _command_start(operation: str, destination: str, vrf: str | None) -> list[str]:
    parts = [operation]
    if vrf not in (None, "global"):
        parts.extend(["vrf", _token(operation, "vrf", vrf)])
    parts.append(_token(operation, "destination", destination))
    return parts


def _command_output(command: list[str], seconds: float) -> Workflow[str]:
    try:
        (reply,) = yield Request([" ".join(command)], "text", timeout=seconds)
    except EosCommandError as error:
        raise DiagnosticCommandError(operation=command[0], device_output=device_message(error)) from error
    return reply.output


def ping(params: PingInput) -> Workflow[PingOutput]:
    """Run native EOS ping with the exact settings supported by the lab release."""
    operation = "ping"
    if params.ttl != PING_TTL:
        raise UnsupportedInput(operation=operation, field="ttl", reason=f"EOS uses its native TTL of {PING_TTL}")
    if not PING_MIN_SIZE <= params.size <= PING_MAX_SIZE:
        raise UnsupportedInput(operation=operation, field="size", reason="EOS accepts datagram sizes from 36 to 18024")
    if params.count > PING_MAX_COUNT:
        raise UnsupportedInput(operation=operation, field="count", reason="EOS accepts up to 2147483647 probes")
    if params.timeout > PING_MAX_TIMEOUT:
        raise UnsupportedInput(operation=operation, field="timeout", reason="EOS accepts up to 3600 seconds")
    parts = _command_start(operation, params.destination, params.vrf)
    parts.extend(["repeat", str(params.count), "size", str(params.size), "timeout", str(params.timeout)])
    if params.source is not None:
        parts.extend(["source", _token(operation, "source", params.source)])
    if params.source_interface is not None:
        parts.extend(["source", _token(operation, "source_interface", params.source_interface)])
    output = yield from _command_output(parts, 10.0 + params.count * (params.timeout + 1))
    return parse_ping(params.destination, output)


def parse_ping(destination: str, output: str) -> PingOutput:
    """Parse an EOS ping report, including successful runs with no replies."""
    counts = PING_STATS.search(output)
    if counts is None:
        raise DiagnosticCommandError(operation="ping", device_output=output)
    sent, received = map(int, counts.groups())
    replies: dict[int, PingReply] = {}
    for match in PING_REPLY.finditer(output):
        host, sequence, elapsed = match.groups()
        replies.setdefault(int(sequence), PingReply(ip_address=_ip(host), rtt_ms=float(elapsed)))
    timing = PING_TIMING.search(output)
    minimum, average, maximum, deviation = map(float, timing.groups()) if timing and received else (None,) * 4
    return PingOutput(
        destination=destination,
        probes_sent=sent,
        probes_received=received,
        rtt_min_ms=minimum,
        rtt_max_ms=maximum,
        rtt_avg_ms=average,
        rtt_stddev_ms=deviation,
        replies=list(replies.values())[:received],
    )


def traceroute(params: TracerouteInput) -> Workflow[TracerouteOutput]:
    """Run EOS traceroute at the hop and wait limits native to the lab release."""
    operation = "traceroute"
    if params.ttl != TRACE_TTL:
        raise UnsupportedInput(operation=operation, field="ttl", reason=f"EOS traces up to {TRACE_TTL} hops")
    if params.timeout != TRACE_TIMEOUT:
        raise UnsupportedInput(operation=operation, field="timeout", reason=f"EOS uses a {TRACE_TIMEOUT}-second wait")
    parts = _command_start(operation, params.destination, params.vrf)
    if params.source is not None:
        parts.extend(["source", _token(operation, "source", params.source)])
    output = yield from _command_output(parts, 10.0 + params.ttl * params.timeout)
    return parse_traceroute(params.destination, output)


def parse_traceroute(destination: str, output: str) -> TracerouteOutput:
    """Parse hop and probe numbers, preserving lost probes as empty entries."""
    hops = {}
    for line in output.splitlines():
        if match := HOP.fullmatch(line):
            hop, row = match.groups()
            probes = _parse_hop(row)
            if probes:
                hops[int(hop)] = TracerouteHop(probes=probes)
    if not hops:
        raise DiagnosticCommandError(operation="traceroute", device_output=output)
    return TracerouteOutput(destination=destination, hops=hops)


def _ip(value: str) -> str | None:
    address = value.rsplit(" (", 1)[-1].removesuffix(")")
    try:
        return str(ip_address(address))
    except ValueError:
        return None


def _parse_hop(row: str) -> dict[int, TracerouteProbe]:
    probes = {}
    address = hostname = None
    for match in PROBE.finditer(row):
        if match["lost"]:
            probes[len(probes) + 1] = TracerouteProbe()
        elif match["rtt"]:
            probes[len(probes) + 1] = TracerouteProbe(
                ip_address=address, host_name=hostname, rtt_ms=float(match["rtt"])
            )
        elif match["address"]:
            address = _ip(match["address"])
            hostname = match["host"] if match["host"] != match["address"] else None
        elif ip := _ip(match["token"]):
            address, hostname = ip, None
    return probes
