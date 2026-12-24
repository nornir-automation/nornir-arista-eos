# Changelog

## 0.1.0 - 2026-12-24

First release. Network engineers can run commands on Arista EOS devices from Nornir tasks through eAPI. It requires Python 3.10 or later and Nornir 3.7 or later.

### Run EOS commands from synchronous and asyncio tasks

Open the `arista_eos` connection from a Nornir task and send commands to the device over HTTPS or HTTP.

- Use `EosClient` in synchronous tasks and `AsyncEosClient` in asyncio tasks. Both take the same arguments.
- Receive each command's output as a dictionary or as CLI text.
- Set TLS verification, a certificate authority file, the request timeout and the `enable` password in the Nornir inventory.
- When EOS rejects a command, read the rejected command, the EOS messages and the output of the earlier commands from `EosCommandError`.

### Run nornir-operations on EOS devices

Run the 16 Operations of the `nornir-operations` catalog on hosts with platform `eos`, in synchronous or asyncio mode. Nornir finds the EOS tasks through entry points.

- Collect device state with the getters, and test reachability with `ping` and `traceroute`.
- Load, compare, commit, confirm and roll back configuration changes through EOS configuration sessions.
- Call `register_operations` if the inventory uses another platform or connection name.

These Operations need the `operations` extra: `pip install "nornir-arista-eos[operations]"`.
