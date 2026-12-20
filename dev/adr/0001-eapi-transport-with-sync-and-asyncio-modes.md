---
status: accepted
date: 2026-12-20
---

# Use eAPI over httpx, and declare both the sync and asyncio connection modes

## Context and problem statement

The package needs a Nornir connection plugin for Arista EOS. Nornir 3.7 lets a connection plugin declare whether tasks can open it from synchronous code, from asyncio code, or from both. Which transport and which modes should the plugin use?

An earlier plugin, `nornir-eos-eapi` in the `arista-eos-mcp` repository, uses eAPI over `httpx` and declares only `asyncio`. It requires Python 3.14.

## Considered options

- Move `nornir-eos-eapi` into this repository unchanged: eAPI, asyncio only.
- Write a minimal plugin with `open` and `close` only, and add command execution later.
- Write a new eAPI plugin that declares both `sync` and `asyncio`.

## Decision outcome

Chosen option: a new eAPI plugin that declares both `sync` and `asyncio`, supporting Python 3.10 and later. The maintainer chose this when the repository was created.

- eAPI is JSON-RPC over HTTPS, so one library, `httpx`, provides both `httpx.Client` and `httpx.AsyncClient` with the same API.
- The request encoding and reply parsing live in `_protocol.py` and do no I/O, so both clients share them.
- Python 3.10 is the lowest version that Nornir 3.7 supports.

### Consequences

- Synchronous Nornir tasks and asyncio code can both use the plugin, under the one name `arista_eos`.
- Each change to request handling needs the same change and test in `EosClient` and `AsyncEosClient`.
- The code cannot use Python features added after 3.10.
- Not known yet: whether `arista-eos-mcp` will replace `nornir-eos-eapi` with this package.
