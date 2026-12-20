# nornir-arista-eos

A [Nornir](https://github.com/nornir-automation/nornir) connection plugin that runs commands on Arista EOS devices through [eAPI](https://arista.github.io/eapi/), the JSON-RPC API that EOS serves over HTTPS at `/command-api`.

The plugin is registered as `arista_eos`. Tasks can open it in either of the two connection modes that Nornir 3.7 provides:

- Synchronous tasks call `host.get_connection("arista_eos", config)` and receive an `EosClient`.
- asyncio tasks call `await host.aget_connection("arista_eos", config)` and receive an `AsyncEosClient`.

Nornir binds each open connection to the mode that opened it. To switch modes on a host, close the connection first.

Status: pre-alpha. The plugin depends on Nornir 3.7, which is a pre-release (`3.7.0b1`).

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

## Development

The project uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run ruff format --check
uv run ruff check
uv run ty check
```

The tests answer requests with eAPI replies written in the test code, so they need no EOS device.

## License

Apache-2.0. See [LICENSE](LICENSE).
