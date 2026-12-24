---
status: accepted; the explicit registration is superseded by 0003
date: 2026-12-21
---

# Register EOS Operations explicitly and use checkpoints for rollback

## Context and problem statement

Nornir Operations define portable input and output models. EOS uses configuration sessions to stage changes and can roll back a timed commit before it is confirmed. An engineer also needs to restore the previous running configuration after a commit becomes permanent.

## Decision outcome

Each Operation has a synchronous task and an asyncio task. Both run the same command sequences and parsers through the client for their mode. This keeps workflow state and output mapping in one implementation while allowing Nornir to enforce runner compatibility.

Users call `register_operations` with the mode, platform, connection, and optional subset. Explicit registration lets the application decide which implementation owns each registry key and whether it may replace an existing one.

Before committing, the task creates an EOS checkpoint of the running configuration. The open connection keeps the session and checkpoint names. Rollback aborts a timer owned by that connection or restores its checkpoint using `configure replace`.

## Consequences

- The Operations rely on the optional `nornir-operations` dependency. The connection plugin can be used on its own.
- A candidate and its rollback checkpoint are tied to the open Nornir connection. An engineer can review a candidate across several runs.
- Closing a connection sends no device commands. EOS keeps the session and checkpoint according to its configured retention.
