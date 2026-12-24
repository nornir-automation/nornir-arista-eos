from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from nornir.core import Nornir
from nornir.core.exceptions import (
    AsyncTaskOnSyncRunError,
    OperationAlreadyRegisteredError,
    OperationNotRegisteredError,
    SyncTaskOnAsyncRunError,
)
from nornir.core.inventory import ConnectionOptions, Host, Hosts, Inventory
from nornir.core.operations import OperationRegistry
from nornir.core.plugins.connections import CapabilityConnectionPluginRegister
from nornir.plugins.runners import AsyncioRunner, ThreadedRunner

from .conftest import EAPI_URL

pytest.importorskip("nornir_operations")

from nornir_operations.config import LoadConfigInput
from nornir_operations.exceptions import (
    CandidateAlreadyLoaded,
    CommitConfigError,
    DiagnosticCommandError,
    LoadConfigError,
    NoCandidateLoaded,
    NoPendingCommit,
    RollbackConfigError,
    UnsupportedInput,
)

from nornir_arista_eos import _config_operations, _diagnostics, operations
from nornir_arista_eos.connection import EosConnection
from nornir_arista_eos.errors import EosCommandError

CAPTURES = Path(__file__).parent / "fixtures" / "eos-4.28.9M-33818481.4289M"
CONNECTION = "arista_eos"
SECOND_URL = "https://192.0.2.11/command-api"


def captured(name):
    return json.loads((CAPTURES / f"{name}.json").read_text())


def replay(eapi, names, url=EAPI_URL, *, lost_reply=None):
    exchanges = iter(names)

    def reply(request):
        name = next(exchanges)
        capture = captured(name)
        rpc = json.loads(request.content)
        assert rpc["params"]["cmds"] == ["enable", *capture["commands"]]
        assert rpc["params"]["format"] == capture["format"]
        if name == lost_reply:
            raise httpx.ReadTimeout("the device reply was lost")
        return httpx.Response(200, json={**capture["reply"], "id": rpc["id"]})

    route = eapi.post(url).mock(side_effect=reply)
    route.reset()
    return route


@pytest.fixture
def inventory():
    CapabilityConnectionPluginRegister.auto_register()
    yield
    CapabilityConnectionPluginRegister.deregister_all()


def make_nornir(mode, *, second=False, connection=CONNECTION, platform=None):
    hosts = Hosts()
    for number in range(10, 12 if second else 11):
        name = f"leaf{number}"
        hosts[name] = Host(
            name=name,
            hostname=f"192.0.2.{number}",
            username="admin",
            password="admin",
            connection_options={connection: ConnectionOptions(platform=platform or f"eos-{mode}")},
        )
    runner = ThreadedRunner() if mode == "sync" else AsyncioRunner()
    return Nornir(inventory=Inventory(hosts=hosts), runner=runner)


async def run(nr, mode, name, params=None, *, connection=CONNECTION):
    arguments = {"connection": connection, "on_failed": True}
    if mode == "sync":
        return nr.run_operation(name, params, **arguments).result()
    return await nr.arun_operation(name, params, **arguments).result()


async def close(nr, mode):
    if mode == "sync":
        nr.close_connections(on_failed=True)
    else:
        await nr.aclose_connections(on_failed=True)


def test_entry_points_register_every_operation_in_both_modes():
    OperationRegistry.load()
    for name, tasks in operations._TASKS.items():
        for mode, task in zip(("sync", "async"), tasks, strict=True):
            registration = OperationRegistry.get(name, "eos", CONNECTION, kind=mode)
            assert registration.task is task
            assert registration.source.kind == "entry_point"
            operations.register_operations(mode=mode, operations=[name])  # The same task is not a conflict.


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_operation_runs_without_explicit_registration(inventory, eapi, mode):
    nr = make_nornir(mode, platform="eos")
    replay(eapi, ["facts"])
    try:
        result = await run(nr, mode, "get_facts")
        assert result["leaf10"][0].result.hostname == "eos1"
    finally:
        await close(nr, mode)


@pytest.mark.parametrize("mode", ["sync", "async"])
def test_registration_respects_conflicts(mode):
    def other_task(task, params): ...

    async def other_atask(task, params): ...

    other, expected = (other_task, operations.get_facts) if mode == "sync" else (other_atask, operations.aget_facts)

    def registered(name):
        return OperationRegistry.get(name, "eos-other", CONNECTION, kind=mode).task

    with pytest.raises(OperationNotRegisteredError):
        registered("get_facts")

    try:
        OperationRegistry.register(operation="get_facts", platform="eos-other", connection=CONNECTION, task=other)
        with pytest.raises(OperationAlreadyRegisteredError):
            operations.register_operations(mode=mode, platform="eos-other", operations=["get_interfaces", "get_facts"])
        with pytest.raises(OperationNotRegisteredError):
            registered("get_interfaces")
        assert registered("get_facts") is other
        operations.register_operations(mode=mode, platform="eos-other", operations=["get_facts"], replace=True)
        assert registered("get_facts") is expected
    finally:
        OperationRegistry.deregister(operation="get_facts", platform="eos-other", connection=CONNECTION)
        OperationRegistry.deregister(operation="get_interfaces", platform="eos-other", connection=CONNECTION)


@pytest.mark.parametrize("connection", [CONNECTION, "eos-alias"])
def test_both_modes_can_be_registered_together(connection):
    key = {"operation": "get_facts", "platform": "eos-both", "connection": connection}
    try:
        for _ in range(2):  # A repeated registration keeps the same tasks.
            for mode in ("sync", "async"):
                operations.register_operations(
                    mode=mode, platform="eos-both", connection=connection, operations=["get_facts"]
                )
        for mode, task in (("sync", operations.get_facts), ("async", operations.aget_facts)):
            registered = OperationRegistry.get(**key, kind=mode).task
            assert getattr(registered, "func", registered) is task
    finally:
        OperationRegistry.deregister(**key)


@pytest.mark.anyio
async def test_getter_outputs_match_in_both_modes(inventory, eapi):
    cases = [
        ("get_facts", None, ["facts"]),
        ("get_interfaces", None, ["interfaces"]),
        ("get_lldp_neighbors", {"interface": "Ethernet1"}, ["lldp"]),
        ("get_lldp_neighbors", {"interface": "Ethernet99"}, ["lldp"]),
        ("get_bgp_neighbors", {"vrf": "global"}, ["bgp"]),
        ("get_bgp_neighbors", {"vrf": "unknown"}, ["bgp"]),
        ("get_bgp_neighbors", None, ["bgp-admin-down"]),
        ("get_environment", None, ["cooling", "temperature", "power", "cpu"]),
        ("get_config", {"sanitized": True, "clean": True}, ["running"]),
        ("get_config", {"source": "startup", "clean": True}, ["startup"]),
    ]
    outputs = {}
    for mode in ("sync", "async"):
        operations.register_operations(mode=mode, platform=f"eos-{mode}")
        nr = make_nornir(mode)
        try:
            outputs[mode] = []
            for operation, params, replies in cases:
                route = replay(eapi, replies)
                result = (await run(nr, mode, operation, params))["leaf10"][0]
                assert result.exception is None
                assert route.call_count == len(replies)
                outputs[mode].append(result.result)
        finally:
            await close(nr, mode)

    assert outputs["sync"] == outputs["async"]
    facts, interfaces, lldp, no_lldp, bgp, no_bgp, bgp_down, environment, running, startup = outputs["sync"]
    assert facts.hostname == "eos1"
    assert facts.vendor == "Arista"
    assert facts.uptime_seconds > 0
    ethernet = interfaces.interfaces["Ethernet1"]
    assert ethernet.is_up
    assert ethernet.is_enabled
    assert ethernet.speed_mbps == 1000
    assert ethernet.mtu_bytes == 1500
    assert ethernet.seconds_since_last_flap > 0
    assert lldp.neighbors["Ethernet1"][0].remote_system_name == "eos2"
    assert no_lldp.neighbors == {}
    peer = bgp.vrfs["global"].peers["192.0.2.2"]
    assert peer.is_up
    assert peer.is_enabled
    assert peer.remote_as == 65002
    assert peer.address_families["ipv4"].accepted_prefixes == 1
    assert no_bgp.vrfs == {}
    assert not bgp_down.vrfs["global"].peers["192.0.2.2"].is_enabled
    assert environment.fans == environment.temperature_sensors == {}
    assert environment.power_supplies is None
    assert environment.cpus["total"].usage_percent > 0
    assert environment.memory.total_ram_bytes > environment.memory.used_ram_bytes > 0
    assert running.source == "running"
    assert "secret sha512 <removed>" in running.config
    assert startup.source == "startup"
    assert "hostname eos1" in startup.config
    assert "Startup-config last modified" not in startup.config


@pytest.mark.anyio
async def test_timed_commit_and_rollback_match_in_both_modes(inventory, eapi, monkeypatch):
    steps = [
        ("load_config", {"config": "interface Loopback123\n description operation fixture"}),
        ("get_config", {"source": "candidate", "sanitized": True}),
        ("diff_config", None),
        ("commit_config", {"revert_in": 120}),
        ("get_commit_status", None),
        ("confirm_commit", None),
        ("rollback_config", None),
        ("get_commit_status", None),
    ]
    exchanges = [
        "load",
        "candidate",
        "diff",
        "staged",
        "checkpoint",
        "commit",
        "status",
        "status",
        "confirm",
        "save",
        "idle",
        "rollback",
        "idle",
    ]
    outputs = {}
    for mode in ("sync", "async"):
        names = iter(("nornir-0123456789ab", "nornir-abcdef012345"))
        monkeypatch.setattr(_config_operations, "_new_name", lambda names=names: next(names))
        operations.register_operations(mode=mode, platform=f"eos-{mode}")
        nr = make_nornir(mode)
        route = replay(eapi, exchanges)
        try:
            outputs[mode] = []
            for operation, params in steps:
                result = (await run(nr, mode, operation, params))["leaf10"][0]
                assert result.exception is None
                outputs[mode].append(result.result)
                if operation == "diff_config":
                    assert result.diff == result.result.device_diff
                    assert not result.changed
            assert route.call_count == len(exchanges)
        finally:
            await close(nr, mode)

    assert outputs["sync"] == outputs["async"]
    loaded, candidate, diff, commit, status, confirmed, rollback, idle = outputs["sync"]
    assert not loaded.replace
    assert "description operation fixture" in candidate.config
    assert diff.changed
    assert "+   description operation fixture" in diff.device_diff
    assert commit.pending_confirmation
    assert not commit.saved
    assert status.pending_confirmation
    assert status.revert_in == 120
    assert confirmed.saved
    assert not rollback.cancelled_pending_commit
    assert not idle.pending_confirmation


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_rejected_load_aborts_and_only_fails_one_host(inventory, eapi, monkeypatch, mode):
    monkeypatch.setattr(_config_operations, "_new_name", lambda: "nornir-0123456789ab")
    operations.register_operations(mode=mode, platform=f"eos-{mode}")
    nr = make_nornir(mode, second=True)
    good = replay(eapi, ["load", "abort"])
    bad = replay(eapi, ["reject-load", "abort", "load", "abort"], SECOND_URL)

    def inputs(host):
        config = "interface Loopback123\n description operation fixture"
        return LoadConfigInput(config=config if host.name == "leaf10" else "unsupported-operation-fixture")

    try:
        results = await run(nr, mode, "load_config", inputs)
        assert results.failed_hosts.keys() == {"leaf11"}
        failure = results["leaf11"][0].exception
        assert isinstance(failure, LoadConfigError)
        assert "Invalid input (at token 0: 'unsupported-operation-fixture')" in str(failure)
        assert bad.call_count == 2

        discarded = await run(nr, mode, "discard_config")
        assert discarded["leaf10"][0].result.discarded
        assert not discarded["leaf11"][0].result.discarded
        assert good.call_count == 2
        retry = await run(nr.filter(name="leaf11"), mode, "load_config", inputs(nr.inventory.hosts["leaf10"]))
        assert not retry.failed
        assert (await run(nr.filter(name="leaf11"), mode, "discard_config"))["leaf11"][0].result.discarded
        assert bad.call_count == 4
    finally:
        await close(nr, mode)


def test_diagnostic_text_parsers_use_captured_replies():
    def output(name):
        return captured(name)["reply"]["result"][-1]["output"]

    ping = _diagnostics.parse_ping("192.0.2.2", output("ping"))
    assert ping.probes_sent == ping.probes_received == 1
    assert ping.replies[0].ip_address == "192.0.2.2"
    assert ping.rtt_min_ms is not None
    assert ping.rtt_min_ms > 0
    loss = _diagnostics.parse_ping("192.0.2.3", output("ping-loss"))
    assert loss.probes_received == 0
    assert not loss.replies
    assert loss.rtt_avg_ms is None

    trace = _diagnostics.parse_traceroute("192.0.2.2", output("trace"))
    assert set(trace.hops[1].probes) == {1, 2, 3}
    assert trace.hops[1].probes[3].ip_address == "192.0.2.2"
    with pytest.raises(DiagnosticCommandError, match="Permission denied"):
        _diagnostics.parse_traceroute("192.0.2.3", output("trace-error"))


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_custom_connection_registration_and_runner_mismatch(inventory, eapi, mode):
    alias = "eos-alias"
    platform = f"eos-{mode}"
    other_mode = "async" if mode == "sync" else "sync"
    expected_mismatch = AsyncTaskOnSyncRunError if mode == "sync" else SyncTaskOnAsyncRunError
    CapabilityConnectionPluginRegister.register(alias, EosConnection)
    operations.register_operations(mode=other_mode, platform=platform, connection=alias)
    nr = make_nornir(mode, connection=alias)
    try:
        mismatch = await run(nr, mode, "get_facts", connection=alias)
        assert isinstance(mismatch["leaf10"][0].exception, expected_mismatch)
        operations.register_operations(mode=mode, platform=platform, connection=alias, replace=True)
        operations.register_operations(mode=mode, platform=platform, connection=alias)
        replay(eapi, ["facts"])
        result = await run(nr, mode, "get_facts", connection=alias)
        assert result["leaf10"][0].result.hostname == "eos1"
    finally:
        await close(nr, mode)


@pytest.mark.anyio
async def test_candidate_edges_and_configure_match_in_both_modes(inventory, eapi, monkeypatch):
    monkeypatch.setattr(_config_operations, "_new_name", lambda: "nornir-0123456789ab")
    outputs = {}
    for mode in ("sync", "async"):
        operations.register_operations(mode=mode, platform=f"eos-{mode}")
        nr = make_nornir(mode)
        try:
            for name, params, expected in (
                ("diff_config", None, NoCandidateLoaded),
                ("commit_config", None, NoCandidateLoaded),
                ("confirm_commit", None, NoPendingCommit),
                ("rollback_config", None, RollbackConfigError),
                ("get_config", {"source": "candidate"}, NoCandidateLoaded),
            ):
                result = await run(nr, mode, name, params)
                assert isinstance(result["leaf10"][0].exception, expected)

            route = replay(eapi, ["replace-load", "abort"])
            params = {"config": "interface Loopback123\n description operation fixture", "replace": True}
            loaded = await run(nr, mode, "load_config", params)
            assert loaded["leaf10"][0].result.replace
            duplicate = await run(nr, mode, "configure", params)
            assert isinstance(duplicate["leaf10"][0].exception, CandidateAlreadyLoaded)
            discarded = await run(nr, mode, "discard_config")
            assert discarded["leaf10"][0].result.discarded
            assert route.call_count == 2

            route = replay(eapi, ["empty-load", "empty-diff", "abort"])
            result = (await run(nr, mode, "configure", {"config": "hostname eos1"}))["leaf10"][0]
            assert not result.failed
            assert not result.changed
            assert not result.result.committed
            assert route.call_count == 3
            outputs[mode] = (discarded["leaf10"][0].result, result.result)
        finally:
            await close(nr, mode)
    assert outputs["sync"] == outputs["async"]


@pytest.mark.anyio
async def test_diagnostics_match_in_both_modes(inventory, eapi):
    cases = [
        ("ping", {"destination": "192.0.2.2", "ttl": 64, "count": 1, "source_interface": "Ethernet1"}, "ping"),
        ("ping", {"destination": "192.0.2.3", "ttl": 64, "count": 1, "timeout": 1}, "ping-loss"),
        (
            "traceroute",
            {"destination": "192.0.2.2", "ttl": 30, "timeout": 5, "source": "192.0.2.1"},
            "trace",
        ),
    ]
    outputs = {}
    for mode in ("sync", "async"):
        operations.register_operations(mode=mode, platform=f"eos-{mode}")
        nr = make_nornir(mode)
        try:
            outputs[mode] = []
            for name, params, capture in cases:
                replay(eapi, [capture])
                result = (await run(nr, mode, name, params))["leaf10"][0]
                assert result.exception is None
                outputs[mode].append(result.result)

            for name, params, capture in (
                ("ping", {"ttl": 64, "count": 1}, "ping-vrf"),
                ("traceroute", {"ttl": 30, "timeout": 5}, "trace-vrf"),
            ):
                replay(eapi, [capture])
                result = await run(nr, mode, name, {**params, "destination": "192.0.2.2", "vrf": "NO-SUCH-VRF"})
                failure = result["leaf10"][0].exception
                assert isinstance(failure, DiagnosticCommandError)
                assert "VRF 'NO-SUCH-VRF' is not active" in str(failure)

            for name in ("ping", "traceroute"):
                rejected = await run(nr, mode, name, {"destination": "192.0.2.2"})
                unsupported = rejected["leaf10"][0].exception
                assert isinstance(unsupported, UnsupportedInput)
                assert unsupported.field == "ttl"
        finally:
            await close(nr, mode)
    assert outputs["sync"] == outputs["async"]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_bgp_device_error_is_isolated(inventory, eapi, mode):
    operations.register_operations(mode=mode, platform=f"eos-{mode}")
    nr = make_nornir(mode, second=True)
    replay(eapi, ["bgp"])
    replay(eapi, ["bgp-rejection"], SECOND_URL)
    try:
        result = await run(nr, mode, "get_bgp_neighbors")
        assert result["leaf10"][0].result.vrfs["global"].peers["192.0.2.2"].is_up
        assert result.failed_hosts.keys() == {"leaf11"}
        failure = result["leaf11"][0].exception
        assert isinstance(failure, EosCommandError)
        assert "Authorization denied for command 'show ip bgp neighbors vrf all'" in str(failure)
    finally:
        await close(nr, mode)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_timed_commit_is_recovered_after_a_lost_reply(inventory, eapi, monkeypatch, mode):
    names = iter(("nornir-0123456789ab", "nornir-abcdef012345"))
    monkeypatch.setattr(_config_operations, "_new_name", lambda: next(names))
    operations.register_operations(mode=mode, platform=f"eos-{mode}")
    nr = make_nornir(mode)
    replies = ["load", "staged", "checkpoint", "commit", "status", "status", "confirm", "save"]
    route = replay(eapi, replies, lost_reply="commit")
    try:
        loaded = await run(nr, mode, "load_config", {"config": "interface Loopback123\n description operation fixture"})
        assert not loaded.failed
        committed = await run(nr, mode, "commit_config", {"revert_in": 120})
        assert isinstance(committed["leaf10"][0].exception, CommitConfigError)
        status = await run(nr, mode, "get_commit_status")
        assert status["leaf10"][0].result.pending_confirmation
        confirmed = await run(nr, mode, "confirm_commit")
        assert confirmed["leaf10"][0].result.saved
        assert route.call_count == len(replies)
    finally:
        await close(nr, mode)
