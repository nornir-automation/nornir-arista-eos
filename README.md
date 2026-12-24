# nornir-arista-eos

A [Nornir](https://github.com/nornir-automation/nornir) connection plugin that runs commands on Arista EOS devices through [eAPI](https://arista.github.io/eapi/), the JSON-RPC API that EOS serves over HTTPS at `/command-api`.

The plugin is registered as `arista_eos`. Tasks can open it in either of the two connection modes that Nornir 3.7 provides:

- Synchronous tasks call `host.get_connection("arista_eos", config)` and receive an `EosClient`.
- asyncio tasks call `await host.aget_connection("arista_eos", config)` and receive an `AsyncEosClient`.

Nornir binds each open connection to the mode that opened it. To switch modes on a host, close the connection first.

Status: pre-alpha. The plugin requires Nornir 3.7 or later and Python 3.10 or later.

## Install

```bash
pip install nornir-arista-eos
```

Nornir discovers the plugin through the `nornir.plugins.capability_connections` entry point, so no import or registration is needed.

## Enable eAPI on the device

eAPI is disabled by default. Enable it on each device:

```text
management api http-commands
   no shutdown
```

## Configure the inventory

The plugin reads the host's `hostname`, `username`, `password` and `port`. If `port` is not set, it connects to 443 for HTTPS or 80 for HTTP. Set connection-specific values under `connection_options.arista_eos`, for example when the host's `port` is the SSH port:

```yaml
leaf1:
  hostname: 192.0.2.10
  username: admin
  password: admin
  platform: eos
  connection_options:
    arista_eos:
      port: 443
      extras:
        verify: false
```

Options accepted in `extras`. Any other key fails when the connection opens.

| Option | Default | Effect |
|--------|---------|--------|
| `transport` | `https` | `https` or `http` |
| `verify` | `true` | Verify the device's TLS certificate |
| `ca_file` | none | PEM bundle of the certificate authorities that signed the device certificates |
| `timeout` | `30` | Time limit in seconds for one request |
| `enable_secret` | none | Password sent with `enable` when a request sets `enable=True` |

Opening the connection sends nothing to the device. The client connects on the first request and reuses the HTTP connection for later requests.

## Run commands from a synchronous task

```python
from nornir import InitNornir
from nornir.core.task import Result, Task

from nornir_arista_eos import CONNECTION_NAME, EosClient


def show_version(task: Task) -> Result:
    client: EosClient = task.host.get_connection(CONNECTION_NAME, task.nornir.config)
    [result] = client.run_commands(["show version"])
    return Result(host=task.host, result=result.output["version"])


nr = InitNornir(config_file="config.yaml")
print(nr.run(task=show_version))
```

## Run commands from asyncio code

```python
from nornir_arista_eos import CONNECTION_NAME, AsyncEosClient


async def show_version(host, config) -> str:
    client: AsyncEosClient = await host.aget_connection(CONNECTION_NAME, config)
    [result] = await client.run_commands(["show version"])
    return result.output["version"]
```

## Command options

`run_commands` takes the same arguments in both modes:

- `output_format`: `json` (default) returns a dictionary per command; `text` returns the CLI text.
- `enable`: run `enable` before the commands, with `enable_secret` if it is set.
- `timeout`: time limit in seconds for this request only.

EOS runs the commands of a request in order and stops at the first command that fails. The plugin then raises `EosCommandError`, which holds:

- `failed_command`: the command that EOS rejected.
- `errors`: the messages that EOS returned for it.
- `outputs`: the output of the commands that ran before it.

Other errors:

- `EosConnectionError`: the device cannot be reached, rejects the credentials, returns an HTTP error, or does not answer within the time limit.
- `EosResponseError`: the reply is not a valid eAPI response.

All three derive from `EosError`.

## Run nornir-operations over eAPI

Install the `operations` extra, which adds [nornir-operations](https://pypi.org/project/nornir-operations/):

```bash
pip install "nornir-arista-eos[operations]"
```

Nornir finds the EOS tasks through entry points, so no import or registration is needed for hosts with platform `eos` and connection `arista_eos`:

```python
from nornir import InitNornir

nr = InitNornir(config_file="config.yaml")
results = nr.run_operation("get_bgp_neighbors", connection="arista_eos").result()
print(results["leaf1"][0].result)
```

For asyncio, select Nornir's `asyncio` runner, then call `await nr.arun_operation(...).result()`. Nornir selects the synchronous or asyncio task from the kind of run.

If your inventory uses another platform name, or you registered the connection plugin under another name, register the tasks once per application and per mode:

```python
from nornir_arista_eos.operations import register_operations

register_operations(mode="sync", platform="arista_eos")
register_operations(mode="async", platform="arista_eos")
```

Pass `connection` for another connection name, `operations=["get_facts", "get_interfaces"]` to register a subset, or `replace=True` to replace tasks for the same keys. To use your own task for platform `eos` and connection `arista_eos`, register it with `OperationRegistry.register(..., replace=True)`. The module also exports the tasks directly, with an `a` prefix for asyncio tasks, such as `get_facts` and `aget_facts`.

Without the `operations` extra, the connection plugin works, but the EOS entry points cannot be loaded. `OperationRegistry.load()` and `OperationRegistry.operations()` then raise an error that names the missing extra.

All 16 catalog Operations are available. They include the six getters, `ping` and `traceroute`, and the configuration workflow from `load_config` to `rollback_config`. Each host returns the catalog's output model, and a device error fails that host independently.

### Configuration sessions

Use the same open Nornir connections for each step.

```python
nr.run_operation(
    "load_config",
    {"config": "interface Loopback123\n description Example"},
    connection="arista_eos",
).result()
diffs = nr.run_operation("diff_config", connection="arista_eos").result()
# Review diffs and handle any failed hosts before continuing.
nr.run_operation(
    "commit_config",
    {"revert_in": 120, "save": True},
    connection="arista_eos",
).result()
status = nr.run_operation("get_commit_status", connection="arista_eos").result()
# Verify the change before confirming.
nr.run_operation("confirm_commit", connection="arista_eos").result()
```

`configure` stages, diffs, and commits in one run. Nornir's dry-run mode shows the diff and discards the candidate. A timed commit saves startup configuration only when confirmed and only if the original commit requested a save. `rollback_config` cancels a pending commit from this connection or restores the running configuration from its last pre-commit checkpoint. The connection forgets the checkpoint on close.

Run `discard_config` before closing if a candidate is still staged. To inspect sessions left by an earlier process, run `show configuration sessions detail` on EOS. After identifying an abandoned session, remove it with `configure session <name> abort`. Checkpoints follow the device's retention policy.

### Validated EOS behavior

The Operations were tested on cEOS `4.28.9M-33818481.4289M`. Getters consume JSON state. Configurations and diffs are returned as ordered CLI documents from eAPI, with `get_config(clean=True)` filtering volatile headers on EOS. EOS supports `sanitized=True` for running and candidate configurations. Startup sanitization and commit messages raise `UnsupportedInput`.

Pass `ttl=64` to `ping` on the tested image. For `traceroute`, pass `ttl=30, timeout=5`. These are the native values used by this cEOS build. Other values, including the catalog defaults where they differ, raise `UnsupportedInput`.

## Development

The project uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync --locked --extra operations
uv run --locked --extra operations pytest --cov
uv run --locked --extra operations ruff format --check
uv run --locked --extra operations ruff check
uv run --locked --extra operations ty check
```

The standard suite runs without an EOS device. Operations tests replay [captured cEOS replies](https://github.com/nornir-automation/nornir-arista-eos/blob/main/tests/fixtures/README.md). Run the [two-node cEOS suite](https://github.com/nornir-automation/nornir-arista-eos/blob/main/tests/lab/README.md) with `pytest -m eos_lab`.

To publish a version, follow the [release guide](https://github.com/nornir-automation/nornir-arista-eos/blob/main/dev/guides/releasing.md). Changes in each version are in the [changelog](https://github.com/nornir-automation/nornir-arista-eos/blob/main/CHANGELOG.md).

## License

Apache-2.0. See [LICENSE](https://github.com/nornir-automation/nornir-arista-eos/blob/main/LICENSE).
