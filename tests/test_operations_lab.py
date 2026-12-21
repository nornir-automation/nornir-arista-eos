"""Opt-in Operations checks against a disposable two-node cEOS topology."""

from __future__ import annotations

import asyncio
import os
from time import monotonic

import pytest
from nornir.core import Nornir
from nornir.core.inventory import ConnectionOptions, Host, Hosts, Inventory
from nornir.core.plugins.connections import CapabilityConnectionPluginRegister
from nornir.plugins.runners import AsyncioRunner, ThreadedRunner

from .test_operations import close, run

pytest.importorskip("nornir_operations")

from nornir_operations.config import LoadConfigInput
from nornir_operations.diagnostics import PingInput, TracerouteInput
from nornir_operations.exceptions import LoadConfigError, UnsupportedInput

from nornir_arista_eos.errors import EosConnectionError
from nornir_arista_eos.operations import register_operations

pytestmark = [pytest.mark.eos_lab, pytest.mark.anyio]

CANDIDATE = "interface Loopback123\n   description nornir-operations-lab"
PEERS = {"eos1": "192.0.2.2", "eos2": "192.0.2.1"}


@pytest.fixture
async def lab(mode):
    CapabilityConnectionPluginRegister.auto_register()
    platform = f"eos-lab-{mode}"
    register_operations(mode=mode, platform=platform)
    hosts = Hosts()
    for name, address in (("eos1", "172.30.39.11"), ("eos2", "172.30.39.12")):
        options = ConnectionOptions(
            platform=platform, extras={"transport": os.getenv("EOS_LAB_TRANSPORT", "http"), "verify": False}
        )
        hosts[name] = Host(
            name=name,
            hostname=os.getenv(f"EOS_LAB_{name.upper()}", address),
            username=os.getenv("EOS_LAB_USERNAME", "admin"),
            password=os.environ["EOS_LAB_PASSWORD"],
            connection_options={"arista_eos": options},
        )
    runner = ThreadedRunner() if mode == "sync" else AsyncioRunner()
    nr = Nornir(inventory=Inventory(hosts=hosts), runner=runner)
    deadline = monotonic() + 45
    while True:
        ready = await run(nr, mode, "get_facts")
        if not ready.failed:
            return nr
        errors = [failed[0].exception for failed in ready.failed_hosts.values()]
        starting = all(isinstance(error, EosConnectionError) and error.status_code is None for error in errors)
        if not starting or monotonic() >= deadline:
            await close(nr, mode)
            pytest.fail(f"cEOS eAPI is unavailable: {errors}")
        await asyncio.sleep(1)


async def execute(nr, mode, operation, params=None):
    results = await run(nr, mode, operation, params)
    for name, results_per_host in results.items():
        assert not results_per_host.failed, (name, operation, results_per_host[0].exception)
    return {name: result[0].result for name, result in results.items()}


async def assert_config(nr, mode, source, present):
    configs = await execute(nr, mode, "get_config", {"source": source, "clean": True})
    for config in configs.values():
        assert ("description nornir-operations-lab" in config.config) is present
    return configs


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_live_operations(lab, mode):
    try:
        assert all(result.hostname == name for name, result in (await execute(lab, mode, "get_facts")).items())
        assert all(
            result.interfaces["Ethernet1"].is_up for result in (await execute(lab, mode, "get_interfaces")).values()
        )
        assert all(
            result.neighbors["Ethernet1"] for result in (await execute(lab, mode, "get_lldp_neighbors")).values()
        )
        bgp = await execute(lab, mode, "get_bgp_neighbors")
        assert all(bgp[name].vrfs["global"].peers[peer].is_up for name, peer in PEERS.items())
        assert all(
            result.memory.total_ram_bytes > 0 for result in (await execute(lab, mode, "get_environment")).values()
        )

        ping = await execute(lab, mode, "ping", lambda host: PingInput(destination=PEERS[host.name], ttl=64, count=1))
        assert all(result.probes_received == 1 for result in ping.values())
        trace = await execute(
            lab, mode, "traceroute", lambda host: TracerouteInput(destination=PEERS[host.name], ttl=30, timeout=5)
        )
        assert all(result.hops[1].probes[1].ip_address == PEERS[name] for name, result in trace.items())
        unsupported = await run(lab, mode, "ping", {"destination": "192.0.2.2"})
        assert all(isinstance(results[0].exception, UnsupportedInput) for results in unsupported.values())

        baseline = await assert_config(lab, mode, "running", False)
        lab.data.dry_run = True
        preview = await execute(lab, mode, "configure", {"config": CANDIDATE, "replace": True})
        assert all(result.diff.changed for result in preview.values())
        assert all(not result.committed for result in preview.values())
        lab.data.dry_run = False
        assert await assert_config(lab, mode, "running", False) == baseline
        assert all(not output.discarded for output in (await execute(lab, mode, "discard_config")).values())

        # One host rejects its candidate while the other completes. Both are usable on a later run.
        def per_host(host):
            config = "unsupported-operation-fixture" if host.name == "eos2" else CANDIDATE
            return LoadConfigInput(config=config)

        result = await run(lab, mode, "load_config", per_host)
        assert result.failed_hosts.keys() == {"eos2"}
        failure = result["eos2"][0].exception
        assert isinstance(failure, LoadConfigError)
        assert "Invalid input" in str(failure)
        discarded = await execute(lab, mode, "discard_config")
        assert discarded["eos1"].discarded
        assert not discarded["eos2"].discarded
    finally:
        await run(lab, mode, "discard_config")
        await close(lab, mode)


@pytest.mark.parametrize("mode", ["sync", "async"])
async def test_live_timed_commit_confirm_and_rollback(lab, mode):
    saved = False
    try:
        baseline = await assert_config(lab, mode, "running", False)
        await assert_config(lab, mode, "startup", False)
        await execute(lab, mode, "load_config", {"config": CANDIDATE})
        await assert_config(lab, mode, "candidate", True)
        diffs = await execute(lab, mode, "diff_config")
        assert all("+   description nornir-operations-lab" in value.device_diff for value in diffs.values())
        assert await assert_config(lab, mode, "running", False) == baseline

        committed = await execute(lab, mode, "commit_config", {"revert_in": 120, "save": True})
        assert all(value.pending_confirmation for value in committed.values())
        assert all(not value.saved for value in committed.values())
        await assert_config(lab, mode, "running", True)
        await assert_config(lab, mode, "startup", False)
        status = await execute(lab, mode, "get_commit_status")
        assert all(value.pending_confirmation and 0 < value.revert_in <= 120 for value in status.values())
        saved = True
        confirmed = await execute(lab, mode, "confirm_commit")
        assert all(value.saved for value in confirmed.values())
        await assert_config(lab, mode, "running", True)
        await assert_config(lab, mode, "startup", True)
        restored = await execute(lab, mode, "rollback_config")
        assert all(not value.cancelled_pending_commit for value in restored.values())
        assert await assert_config(lab, mode, "running", False) == baseline

        await execute(lab, mode, "load_config", {"config": CANDIDATE})
        await execute(lab, mode, "commit_config", {"revert_in": 120, "save": False})
        aborted = await execute(lab, mode, "rollback_config")
        assert all(value.cancelled_pending_commit for value in aborted.values())
        assert await assert_config(lab, mode, "running", False) == baseline

        applied = await execute(lab, mode, "configure", {"config": CANDIDATE, "save": True})
        assert all(value.committed and value.saved for value in applied.values())
        await assert_config(lab, mode, "startup", True)
        await assert_config(lab, mode, "running", True)
    finally:
        try:
            await run(lab, mode, "discard_config")
            if saved:
                await execute(lab, mode, "rollback_config")
                for host in lab.inventory.hosts.values():
                    if mode == "sync":
                        client = host.get_connection("arista_eos", lab.config)
                        client.run_commands(["copy running-config startup-config"], enable=True)
                    else:
                        client = await host.aget_connection("arista_eos", lab.config)
                        await client.run_commands(["copy running-config startup-config"], enable=True)
        finally:
            await close(lab, mode)
