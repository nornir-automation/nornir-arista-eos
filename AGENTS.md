# AGENTS.md

Instructions for AI coding agents that work in this repository. This file is the single source of truth: `CLAUDE.md` and any other agent adapter import it.

## Project

`nornir-arista-eos` is a Nornir connection plugin that runs commands on Arista EOS devices through eAPI (JSON-RPC over HTTPS at `/command-api`). Nornir loads it under the name `arista_eos` from the `nornir.plugins.capability_connections` entry point in `pyproject.toml`.

The plugin declares both Nornir 3.7 connection modes, `sync` and `asyncio`. Nornir binds each open connection to the mode that opened it.

## Layout

- `src/nornir_arista_eos/connection.py`: `EosConnection`, the plugin class that Nornir instantiates. It creates the client in `open`/`aopen` and closes it in `close`/`aclose`.
- `src/nornir_arista_eos/client.py`: `EosClient` (synchronous, `httpx.Client`) and `AsyncEosClient` (asyncio, `httpx.AsyncClient`).
- `src/nornir_arista_eos/_protocol.py`: builds `runCmds` requests and parses replies without network I/O. Both clients use it, so a protocol change goes here once.
- `src/nornir_arista_eos/operations.py`: the synchronous and asyncio tasks for `nornir-operations`. Each task has a `nornir.plugins.operation_tasks` entry point in `pyproject.toml`.
- `src/nornir_arista_eos/options.py`: `EosOptions`, the options read from the connection's Nornir `extras`.
- `src/nornir_arista_eos/errors.py`: the exceptions; all derive from `EosError`.
- `tests/`: pytest suite. `respx` answers HTTP requests, so no EOS device is needed.
- `dev/`: reference for humans. Decision records are in `dev/adr/`.

## Commands

```bash
uv sync                     # install the package and the dev tools
uv run pytest --cov         # tests with coverage
uv run ruff format          # format
uv run ruff check           # lint
uv run ty check             # type-check
```

Run all four checks before a commit. CI (`.github/workflows/ci.yml`) runs them and tests on Python 3.10 to 3.14.

## Conventions

- Support Python 3.10 and later: no `type` statements, no `except*`, no features added after 3.10.
- Keep the synchronous and asyncio clients identical in behaviour. A change to one needs the same change and test in the other.
- `open` and `aopen` must not contact the device, and `close` and `aclose` must be safe to call more than once. Nornir's `AsyncCapabilityConnectionPlugin` contract requires the second rule.
- `aopen` must not block the event loop: work that reads files, such as loading CA certificates, runs in `asyncio.to_thread`.
- Raise an `EosError` subclass for device, transport and reply errors. Raise `ValueError` for invalid arguments.
- Every option in `EosOptions` needs a docstring and a row in the README options table.
- Google-style docstrings. Ruff enforces them.
