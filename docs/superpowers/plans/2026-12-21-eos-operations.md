# EOS Operations Implementation Plan

> For agentic workers using Superpowers, execute each task through the executing-plans skill and verify the corresponding tests before moving on.

**Goal** — Implement all 16 nornir-operations contracts over EOS eAPI in sync and async mode.

**Architecture** — Public tasks in `nornir_arista_eos.operations` invoke shared command builders, parsers, and configuration workflows. Each open connection retains its own candidate, checkpoint, and deferred save state. The eAPI clients remain unchanged.

**Design record** — [ADR 0002](../../../dev/adr/0002-explicit-eos-operations-and-checkpoint-rollback.md).

## Constraints

Support Python 3.10 through 3.14. Require the operations extra only for the public task module. Register tasks explicitly and use the same behavior in both modes. Keep close local. Use cEOS captures for reply fixtures and run the live workflow on isolated switches.

## Tasks

- [x] Pin the operation contracts in `pyproject.toml` and `uv.lock`. Add registration tests for subsets, collisions, and mode selection. Implement explicit registration and install the extra in CI.
- [x] Capture getter and diagnostic replies on the two-node lab. Add parsing and Nornir integration tests, then implement the command builders and output models.
- [x] Capture candidate, diff, checkpoint, timer, and rejection replies. Test change ordering and cleanup, then implement the shared workflow and connection state.
- [x] Exercise all Operations in both modes on the two-node lab and verify the running configuration before, during, and after rollback. Document setup and the workflow in the README and record the architecture in ADR 0002. Run coverage, format, lint, and type checks.
