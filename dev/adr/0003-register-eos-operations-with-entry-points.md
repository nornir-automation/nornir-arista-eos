---
status: accepted
date: 2026-12-24
---

# Register EOS Operations with entry points

## Context and problem statement

[Record 0002](0002-explicit-eos-operations-and-checkpoint-rollback.md) requires each application to call `register_operations`. In Nornir 3.7.0b1, a key held one task, so the application had to choose the synchronous or the asyncio task. Nornir 3.7.0 stores one task per `(operation, platform, connection, kind)` key and selects the kind from the run.

## Decision outcome

The package declares two `nornir.plugins.operation_tasks` entry points per Operation, one with the suffix `.sync` and one with `.async`, for platform `eos` and connection `arista_eos`. Engineers run the Operations without a registration call.

`register_operations` remains for other platform and connection names. The checkpoint and rollback decisions of record 0002 still apply.

## Consequences

- An application that uses its own task for one of these keys registers it with `replace=True`. Without it, Nornir reports a conflict.
- The entry points are declared even when the `operations` extra is not installed. The connection plugin still works, but `OperationRegistry.load()` and `OperationRegistry.operations()` raise `OperationEntryPointError`, which names the missing extra.
- A new Operation needs two entry points in `pyproject.toml`. A test compares them with the tasks in `operations.py`.
