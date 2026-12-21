"""Read EOS state using structured eAPI replies."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from nornir_operations.exceptions import UnsupportedInput
from nornir_operations.getters import (
    BgpAddressFamily,
    BgpPeer,
    BgpVrf,
    Cpu,
    Fan,
    GetBgpNeighborsOutput,
    GetConfigOutput,
    GetEnvironmentOutput,
    GetFactsOutput,
    GetInterfacesOutput,
    GetLldpNeighborsOutput,
    Interface,
    LldpNeighbor,
    Memory,
    PowerSupply,
    TemperatureSensor,
)

from nornir_arista_eos._config_operations import read_candidate
from nornir_arista_eos._operation_requests import UNCONVERTED_COMMAND, Request
from nornir_arista_eos.errors import EosCommandError

if TYPE_CHECKING:
    from typing import Any

    from nornir_operations.getters import AddressFamily, GetConfigInput, LldpCapability

    from nornir_arista_eos._config_operations import Workflow
    from nornir_arista_eos._operation_state import OperationState

MAC_ADDRESS = re.compile(r"[0-9a-f]{12}", re.IGNORECASE)
LLDP_CAPABILITIES: dict[str, LldpCapability] = {
    "other": "other",
    "repeater": "repeater",
    "bridge": "bridge",
    "wlanaccesspoint": "wlan-access-point",
    "router": "router",
    "telephone": "telephone",
    "docsiscabledevice": "docsis-cable-device",
    "station": "station",
    "stationonly": "station",
}
FULL_PERCENT = 100.0


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _nonnegative(value: Any) -> Any:  # noqa: ANN401 - eAPI field
    return value if isinstance(value, (int, float)) and value >= 0 else None


def _mac(value: str) -> str | None:
    raw = value.replace(":", "").replace(".", "").replace("-", "")
    if raw != "000000000000" and MAC_ADDRESS.fullmatch(raw):
        return ":".join(raw[index : index + 2] for index in range(0, len(raw), 2)).upper()
    return None


def facts() -> Workflow[GetFactsOutput]:
    """Read device identity and uptime."""
    version, hostname = yield Request(["show version", "show hostname"])
    return parse_facts(version.output, hostname.output)


def parse_facts(version: dict[str, Any], hostname: dict[str, Any]) -> GetFactsOutput:
    """Map EOS version and hostname fields."""
    return GetFactsOutput(
        hostname=_text(hostname.get("hostname")),
        fqdn=_text(hostname.get("fqdn")),
        vendor=_text(version.get("mfgName")),
        model=_text(version.get("modelName")),
        serial_number=_text(version.get("serialNumber")),
        os_version=_text(version.get("version")),
        uptime_seconds=_nonnegative(version.get("uptime")),
    )


def interfaces() -> Workflow[GetInterfacesOutput]:
    """Read all interfaces and the device clock used to age the last flap."""
    ports, clock = yield Request(["show interfaces", "show clock"])
    return parse_interfaces(ports.output, clock.output)


def parse_interfaces(ports: dict[str, Any], clock: dict[str, Any]) -> GetInterfacesOutput:
    """Convert EOS interface bandwidth and absolute flap timestamps."""
    return GetInterfacesOutput(
        interfaces={name: _interface(data, clock.get("utcTime")) for name, data in ports["interfaces"].items()}
    )


def _interface(data: dict[str, Any], now: float | None) -> Interface:
    changed_at = data.get("lastStatusChangeTimestamp", 0)
    bandwidth = data.get("bandwidth", 0)
    return Interface(
        is_up=data["lineProtocolStatus"] == "up",
        is_enabled=data["interfaceStatus"] != "disabled",
        description=_text(data.get("description")),
        speed_mbps=bandwidth / 1_000_000 if bandwidth and bandwidth > 0 else None,
        mtu_bytes=data.get("mtu") if data.get("mtu", 0) > 0 else None,
        mac_address=_mac(data.get("physicalAddress") or ""),
        seconds_since_last_flap=max(0.0, now - changed_at)
        if now is not None and changed_at and changed_at > 0
        else None,
    )


def lldp(interface: str | None) -> Workflow[GetLldpNeighborsOutput]:
    """Read details from EOS, applying the interface filter locally."""
    neighbors, aggregates = yield Request(["show lldp neighbors detail", "show port-channel dense"])
    return parse_lldp(neighbors.output, aggregates.output, interface)


def parse_lldp(neighbors: dict[str, Any], aggregates: dict[str, Any], interface: str | None) -> GetLldpNeighborsOutput:
    """Read advertised neighbor details and local port-channel membership."""
    parents = {
        member: name
        for name, aggregate in aggregates.get("portChannels", {}).items()
        for member in aggregate.get("ports", {})
    }
    output: dict[str, list[LldpNeighbor]] = {}
    for port, data in neighbors.get("lldpNeighbors", {}).items():
        if interface is not None and port.lower() != interface.lower():
            continue
        if entries := data.get("lldpNeighborInfo"):
            output[port] = [_neighbor(entry, parents.get(port)) for entry in entries]
    return GetLldpNeighborsOutput(neighbors=output)


def _neighbor(peer: dict[str, Any], parent: str | None) -> LldpNeighbor:
    capabilities = peer.get("systemCapabilities")
    available = enabled = None
    if isinstance(capabilities, dict):
        available = sorted(LLDP_CAPABILITIES[key.lower()] for key in capabilities if key.lower() in LLDP_CAPABILITIES)
        enabled = sorted(
            LLDP_CAPABILITIES[key.lower()]
            for key, active in capabilities.items()
            if key.lower() in LLDP_CAPABILITIES and active
        )
    remote = peer.get("neighborInterfaceInfo", {})
    chassis = _text(peer.get("chassisId"))
    if chassis and peer.get("chassisIdType") == "macAddress":
        chassis = _mac(chassis)
    remote_port = _text(remote.get("interfaceId_v2")) or _text((remote.get("interfaceId") or "").strip('"'))
    return LldpNeighbor(
        parent_interface=parent,
        remote_system_name=_text(peer.get("systemName")),
        remote_system_description=_text(peer.get("systemDescription")),
        remote_chassis_id=chassis,
        remote_port=remote_port,
        remote_port_description=_text(remote.get("interfaceDescription")),
        remote_system_capabilities=available,
        remote_system_enabled_capabilities=enabled,
    )


def bgp(vrf: str | None) -> Workflow[GetBgpNeighborsOutput]:
    """Read both address families and apply the VRF filter locally."""
    v4, v6, summary4, summary6 = yield Request(
        [
            "show ip bgp neighbors vrf all",
            "show ipv6 bgp peers vrf all",
            "show ip bgp summary vrf all",
            "show ipv6 bgp summary vrf all",
        ]
    )
    return parse_bgp(v4.output, v6.output, summary4.output, summary6.output, vrf)


def parse_bgp(
    v4: dict[str, Any], v6: dict[str, Any], summary4: dict[str, Any], summary6: dict[str, Any], vrf: str | None
) -> GetBgpNeighborsOutput:
    """Join peer detail and per-family prefix counts."""
    details4, details6 = v4["vrfs"], v6["vrfs"]
    stats4, stats6 = summary4["vrfs"], summary6["vrfs"]
    output: dict[str, BgpVrf] = {}
    for name in details4.keys() | details6.keys() | stats4.keys() | stats6.keys():
        normalized = "global" if name == "default" else name
        if vrf is not None and vrf != normalized:
            continue
        ipv4 = stats4.get(name, {})
        ipv6 = stats6.get(name, {})
        peers: dict[str, BgpPeer] = {}
        for details in (details4, details6):
            for peer in details.get(name, {}).get("peerList", []):
                address = peer["peerAddress"]
                peers[address] = _bgp_peer(peer, ipv4.get("peers", {}).get(address), ipv6.get("peers", {}).get(address))
        output[normalized] = BgpVrf(router_id=_router_id(ipv4.get("routerId") or ipv6.get("routerId")), peers=peers)
    return GetBgpNeighborsOutput(vrfs=output)


def _router_id(value: object) -> str | None:
    return _text(value) if value != "0.0.0.0" else None


def _asn(value: str | int | None) -> int | None:
    if isinstance(value, str) and "." in value:
        high, low = value.split(".", 1)
        value = int(high) * 65536 + int(low)
    return int(value) or None if value else None


def _bgp_peer(peer: dict[str, Any], ipv4: dict[str, Any] | None, ipv6: dict[str, Any] | None) -> BgpPeer:
    address_families: dict[AddressFamily, BgpAddressFamily] = {}
    enabled = True
    for family, summary, sent, received in (
        ("ipv4", ipv4, "prefixesSent", "prefixesReceived"),
        ("ipv6", ipv6, "v6PrefixesSent", "v6PrefixesReceived"),
    ):
        if summary is not None or peer.get(sent, 0) or peer.get(received, 0):
            stats = summary or {}
            address_families[family] = BgpAddressFamily(
                sent_prefixes=_nonnegative(peer.get(sent)),
                received_prefixes=_nonnegative(stats.get("prefixReceived", peer.get(received))),
                accepted_prefixes=_nonnegative(stats.get("prefixAccepted")),
            )
            enabled = enabled and stats.get("peerStateIdleReason") != "Admin"
    return BgpPeer(
        is_enabled=enabled and peer.get("idleReason") != "Administratively shut down",
        is_up=peer["state"] == "Established",
        local_as=_asn(peer.get("localAsn")),
        remote_as=_asn(peer.get("asn")),
        remote_id=_router_id(peer.get("routerId")),
        description=_text(peer.get("description")),
        uptime_seconds=_nonnegative(peer.get("establishedTime") if peer["state"] == "Established" else None),
        address_families=address_families or None,
    )


def environment() -> Workflow[GetEnvironmentOutput]:
    """Read environment sections independently where unsupported JSON is possible."""
    fans = yield from _optional_environment("show system environment cooling")
    temperature = yield from _optional_environment("show system environment temperature")
    power = yield from _optional_environment("show system environment power")
    processes = yield from _optional_environment("show processes top once")
    output = parse_environment(fans or {}, temperature or {}, power, processes)
    if output.memory is None:
        (version,) = yield Request(["show version"])
        total = _nonnegative(version.output.get("memTotal"))
        free = _nonnegative(version.output.get("memFree"))
        if total is not None:
            memory = _memory({"memTotal": total, "memUsed": total - free if free is not None else None})
            return output.model_copy(update={"memory": memory})
    return output


def _optional_environment(command: str) -> Workflow[dict[str, Any] | None]:
    try:
        (reply,) = yield Request([command])
    except EosCommandError as error:
        if error.code == UNCONVERTED_COMMAND or error.errors == ["There seem to be no power supplies connected."]:
            return None
        raise
    return reply.output


def parse_environment(
    cooling: dict[str, Any], temperature: dict[str, Any], power: dict[str, Any] | None, top: dict[str, Any] | None
) -> GetEnvironmentOutput:
    """Convert CPU idle percentage and memory from KiB to bytes."""
    trays = cooling.get("fanTraySlots")
    fans = {tray["label"]: Fan(is_ok=tray["status"] == "ok") for tray in trays} if trays is not None else None
    supplies = (power or {}).get("powerSupplies")
    return GetEnvironmentOutput(
        fans=fans,
        temperature_sensors=_temperature_sensors(temperature),
        power_supplies={name: _power_supply(data) for name, data in supplies.items()} if supplies is not None else None,
        cpus=_cpus((top or {}).get("cpuInfo")),
        memory=_memory((top or {}).get("memInfo", {}).get("physicalMem")),
    )


def _power_supply(data: dict[str, Any]) -> PowerSupply:
    return PowerSupply(
        is_ok=data.get("state") == "ok",
        output_watts=_nonnegative(data.get("outputPower")),
        capacity_watts=_nonnegative(data.get("capacity")),
    )


def _temperature_sensors(temperature: dict[str, Any]) -> dict[str, TemperatureSensor] | None:
    onboard = temperature.get("tempSensors")
    slots = [*temperature.get("cardSlots", []), *temperature.get("powerSupplySlots", [])]
    if onboard is None and not slots:
        return None
    sensors = {sensor["name"]: _temperature(sensor) for sensor in onboard or []}
    for slot in slots:
        for sensor in slot.get("tempSensors", []):
            location = _text(slot.get("label")) or _text(slot.get("name"))
            name = f"{location}/{sensor['name']}" if location else sensor["name"]
            sensors[name] = _temperature(sensor)
    return sensors


def _temperature(sensor: dict[str, Any]) -> TemperatureSensor:
    value = sensor.get("currentTemperature")
    alert = sensor.get("overheatThreshold")
    critical = sensor.get("criticalThreshold")
    return TemperatureSensor(
        temperature_celsius=value,
        is_alert=value > alert if value is not None and alert is not None else None,
        is_critical=value > critical if value is not None and critical is not None else None,
    )


def _cpus(cpu_info: dict[str, Any] | None) -> dict[str, Cpu] | None:
    if cpu_info is None:
        return None
    cpus = {}
    for name, data in cpu_info.items():
        idle = data.get("idle")
        usage = FULL_PERCENT - idle if isinstance(idle, (float, int)) and 0 <= idle <= FULL_PERCENT else None
        cpus["total" if name == "%Cpu(s)" else name] = Cpu(usage_percent=usage)
    return cpus


def _memory(physical: dict[str, Any] | None) -> Memory | None:
    if physical is None:
        return None
    total = _nonnegative(physical.get("memTotal"))
    used = _nonnegative(physical.get("memUsed"))
    return Memory(
        total_ram_bytes=int(total * 1024) if total is not None else None,
        used_ram_bytes=int(used * 1024) if used is not None else None,
    )


def config(state: OperationState, params: GetConfigInput) -> Workflow[GetConfigOutput]:
    """Fetch the ordered EOS configuration document, applying filters on-device."""
    modifiers = ""
    if params.sanitized:
        if params.source == "startup":
            raise UnsupportedInput(
                operation="get_config", field="sanitized", reason="EOS cannot sanitize startup-config"
            )
        modifiers += " sanitized"
    if params.clean:
        modifiers += " | exclude ^! (Command:|Startup-config last modified at )"
    if params.source == "candidate":
        output = yield from read_candidate(state, "get_config", modifiers)
    else:
        (reply,) = yield Request([f"show {params.source}-config{modifiers}"], "text")
        output = reply.output
    return GetConfigOutput(source=params.source, config=output)
