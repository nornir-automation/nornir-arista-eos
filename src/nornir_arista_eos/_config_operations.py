"""EOS candidate, commit, and checkpoint workflows shared by both modes."""

from __future__ import annotations

import math
import uuid
from asyncio import CancelledError
from collections.abc import Generator
from contextlib import suppress
from typing import TYPE_CHECKING, TypeVar

from nornir_operations.config import (
    CommitConfigOutput,
    ConfigureOutput,
    ConfirmCommitOutput,
    DiffConfigOutput,
    DiscardConfigOutput,
    GetCommitStatusOutput,
    LoadConfigOutput,
    RollbackConfigOutput,
)
from nornir_operations.exceptions import (
    CandidateAlreadyLoaded,
    CommitConfigError,
    LoadConfigError,
    NoCandidateLoaded,
    NoPendingCommit,
    PendingCommitExists,
    RollbackConfigError,
    UnsupportedInput,
)

from nornir_arista_eos._operation_requests import UNCONVERTED_COMMAND, Request, device_message
from nornir_arista_eos._operation_state import CommitAttempt
from nornir_arista_eos._protocol import CommandResult
from nornir_arista_eos.errors import EosCommandError, EosError

if TYPE_CHECKING:
    from typing import Any

    from nornir_operations.config import CommitConfigInput, ConfigureInput, LoadConfigInput

    from nornir_arista_eos._operation_state import OperationState

_Output = TypeVar("_Output")
Workflow = Generator[Request, list[CommandResult], _Output]

SESSION_STATUS = "show configuration sessions detail"
UPTIME = "show uptime"
SAVE = "copy running-config startup-config"
MAX_REVERT_SECONDS = 359999


def _new_name() -> str:
    return f"nornir-{uuid.uuid4().hex[:12]}"


def _candidate_name(state: OperationState, operation: str) -> str:
    if state.candidate is None:
        raise NoCandidateLoaded(operation=operation)
    return state.candidate


def read_candidate(state: OperationState, operation: str, suffix: str) -> Workflow[str]:
    """Read the staged config or diff and forget a stale session."""
    yield from _reconcile_if_needed(state)
    name = _candidate_name(state, operation)
    try:
        (reply,) = yield Request([f"show session-config named {name}{suffix}"], "text")
    except EosCommandError as error:
        if _session_is_missing(error, name):
            state.candidate = None
            raise NoCandidateLoaded(operation=operation) from error
        raise
    return reply.output


def _session_is_missing(error: EosCommandError, name: str) -> bool:
    return any(
        message
        in {
            f"Session {name} does not exist",
            f"Cannot commit non-existent session {name}.",
            f"Cannot abort non-existent session {name}.",
        }
        for message in error.errors
    )


def _load_lines(config: str, operation: str) -> list[str]:
    lines = [line.strip() for line in config.splitlines() if line.strip() and not line.lstrip().startswith("!")]
    if lines and lines[-1].lower() == "end":
        lines.pop()
    if not lines:
        raise UnsupportedInput(operation=operation, field="config", reason="no EOS configuration commands")
    for line in lines:
        words = line.lower().split()
        if words[0] in {"abort", "commit", "configure", "end", "quit"}:
            raise UnsupportedInput(
                operation=operation, field="config", reason=f"{words[0]} ends or switches the session"
            )
    return lines


def load(state: OperationState, params: LoadConfigInput, operation: str = "load_config") -> Workflow[LoadConfigOutput]:
    """Stage commands in a new EOS session, and abort on a rejected command."""
    yield from _reconcile_if_needed(state)
    if state.candidate is not None:
        raise CandidateAlreadyLoaded(operation=operation)
    lines = _load_lines(params.config, operation)
    name = _new_name()
    enter = f"configure session {name}"
    commands = [enter, *lines, "end"]
    if params.replace:
        commands.insert(1, "rollback clean-config")
    state.candidate = name
    try:
        yield Request(commands)
    except CancelledError:
        with suppress(EosError):
            yield from discard(state)
        raise
    except EosError as error:
        if isinstance(error, EosCommandError) and error.failed_command in ("enable", enter):
            state.candidate = None
        else:
            try:
                yield from discard(state)
            except EosError as cleanup:
                message = f"{device_message(error)}\nSession cleanup failed: {device_message(cleanup)}"
                raise LoadConfigError(operation=operation, device_output=message) from error
        raise LoadConfigError(operation=operation, device_output=device_message(error)) from error
    return LoadConfigOutput(replace=params.replace)


def diff(state: OperationState, operation: str = "diff_config") -> Workflow[DiffConfigOutput]:
    """Return the unified diff as rendered by EOS."""
    device_diff = yield from read_candidate(state, operation, " diffs")
    return DiffConfigOutput(device_diff=device_diff, unified_diff=device_diff, changed=bool(device_diff.strip()))


def discard(state: OperationState) -> Workflow[DiscardConfigOutput]:
    """Abort the staged session without touching a timed commit."""
    yield from _reconcile_if_needed(state)
    name = state.candidate
    if name is None:
        return DiscardConfigOutput(discarded=False)
    try:
        yield Request([f"configure session {name} abort"])
    except EosCommandError as error:
        if not _session_is_missing(error, name):
            raise
        state.candidate = None
        return DiscardConfigOutput(discarded=False)
    state.candidate = None
    return DiscardConfigOutput(discarded=True)


def _session_status(state: OperationState) -> Workflow[tuple[str | None, int | None]]:
    try:
        sessions, uptime = yield Request([SESSION_STATUS, UPTIME])
        snapshot = sessions.output["sessions"]
        clock = uptime.output
    except EosCommandError as error:
        if error.failed_command != UPTIME or error.code != UNCONVERTED_COMMAND:
            raise
        snapshot = error.outputs[0]["sessions"]
        clock = {}
    if attempt := state.commit_attempt:
        phase = snapshot.get(attempt.session, {}).get("state")
        if phase != "pending":
            _record_commit(state, attempt, waiting=phase == "pendingCommitTimer")
        state.commit_attempt = None

    pending = next((name for name, data in snapshot.items() if data.get("state") == "pendingCommitTimer"), None)
    if pending != state.pending:
        _clear_pending(state)
    return pending, _remaining(snapshot[pending], clock) if pending else None


def _reconcile_if_needed(state: OperationState) -> Workflow[None]:
    if state.commit_attempt:
        yield from _session_status(state)


def _clear_pending(state: OperationState) -> None:
    state.pending = None
    state.save_on_confirm = False


def _record_commit(state: OperationState, attempt: CommitAttempt, *, waiting: bool) -> None:
    state.candidate = None
    state.checkpoint = attempt.checkpoint
    state.commit_attempt = None
    if waiting:
        state.pending = attempt.session
        state.save_on_confirm = attempt.save


def _remaining(session: dict[str, Any], uptime: dict[str, Any]) -> int | None:
    deadline = session.get("commitBy")
    elapsed = uptime.get("upTime")
    if isinstance(deadline, (int, float)) and isinstance(elapsed, (int, float)):
        return max(0, math.ceil(deadline - elapsed))
    return None


def status(state: OperationState) -> Workflow[GetCommitStatusOutput]:
    """Report the device's pending commit timer."""
    pending, remaining = yield from _session_status(state)
    return GetCommitStatusOutput(pending_confirmation=pending is not None, revert_in=remaining)


def _commit_timer(params: CommitConfigInput, operation: str) -> str:
    if params.message is not None:
        raise UnsupportedInput(operation=operation, field="message", reason="EOS cannot attach a commit message")
    seconds = params.revert_in
    if seconds is None:
        return ""
    if seconds > MAX_REVERT_SECONDS:
        raise UnsupportedInput(operation=operation, field="revert_in", reason="EOS accepts up to 99:59:59")
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f" timer {hours:02}:{minutes:02}:{seconds:02}"


def commit(
    state: OperationState, params: CommitConfigInput, operation: str = "commit_config"
) -> Workflow[CommitConfigOutput]:
    """Checkpoint running configuration and commit the current candidate."""
    if state.candidate is None and state.pending is None and state.commit_attempt is None:
        raise NoCandidateLoaded(operation=operation)
    try:
        pending, _ = yield from _session_status(state)
        if pending is not None:
            raise PendingCommitExists(operation=operation)
        name = _candidate_name(state, operation)
        timer = _commit_timer(params, operation)
        checkpoint = _new_name()
        yield Request([f"configure checkpoint save {checkpoint}"])
        attempt = CommitAttempt(name, checkpoint, params.save)
        state.commit_attempt = attempt
        try:
            yield Request([f"configure session {name} commit{timer}"])
        except EosCommandError as error:
            state.commit_attempt = None
            if _session_is_missing(error, name):
                state.candidate = None
                raise NoCandidateLoaded(operation=operation) from error
            raise
        _record_commit(state, attempt, waiting=bool(timer))
        if timer:
            return CommitConfigOutput(pending_confirmation=True, saved=False)
        if params.save:
            yield Request([SAVE])
    except EosError as error:
        raise CommitConfigError(operation=operation, device_output=device_message(error)) from error
    return CommitConfigOutput(pending_confirmation=False, saved=params.save)


def confirm(state: OperationState) -> Workflow[ConfirmCommitOutput]:
    """Make this connection's timed commit permanent and honor its save flag."""
    operation = "confirm_commit"
    if state.pending is None and state.commit_attempt is None:
        raise NoPendingCommit(operation=operation)
    try:
        pending, _ = yield from _session_status(state)
        if pending is None or pending != state.pending:
            raise NoPendingCommit(operation=operation)
        try:
            yield Request([f"configure session {pending} commit"])
        except EosCommandError as error:
            if _session_is_missing(error, pending):
                _clear_pending(state)
                raise NoPendingCommit(operation=operation) from error
            raise
        save = state.save_on_confirm
        _clear_pending(state)
        if save:
            yield Request([SAVE])
    except EosError as error:
        raise CommitConfigError(operation=operation, device_output=device_message(error)) from error
    return ConfirmCommitOutput(saved=save)


def rollback(state: OperationState) -> Workflow[RollbackConfigOutput]:
    """Cancel this connection's timed commit or restore its last pre-commit checkpoint."""
    operation = "rollback_config"
    if state.checkpoint is None and state.commit_attempt is None:
        raise RollbackConfigError(operation=operation, device_output="this connection has no checkpoint")
    try:
        pending, _ = yield from _session_status(state)
        if pending is not None:
            if pending != state.pending:
                raise RollbackConfigError(
                    operation=operation, device_output="another EOS session owns the pending commit"
                )
            yield Request([f"configure session {pending} abort"])
            _clear_pending(state)
            return RollbackConfigOutput(cancelled_pending_commit=True)
        if state.checkpoint is None:
            raise RollbackConfigError(operation=operation, device_output="this connection has no checkpoint")
        yield Request([f"configure replace checkpoint:{state.checkpoint}"])
    except EosError as error:
        raise RollbackConfigError(operation=operation, device_output=device_message(error)) from error
    return RollbackConfigOutput(cancelled_pending_commit=False)


def configure(state: OperationState, params: ConfigureInput, *, dry_run: bool) -> Workflow[ConfigureOutput]:
    """Load, diff, and commit or discard the candidate in one workflow."""
    operation = "configure"
    if state.candidate is not None and state.commit_attempt is None:
        raise CandidateAlreadyLoaded(operation=operation)
    _commit_timer(params, operation)
    if state.pending is not None:
        pending, _ = yield from _session_status(state)
        if pending is not None:
            raise PendingCommitExists(operation=operation)
    yield from load(state, params, operation)
    try:
        difference = yield from diff(state, operation)
        if dry_run or not difference.changed:
            yield from discard(state)
            return ConfigureOutput(diff=difference, committed=False, pending_confirmation=False, saved=False)
        committed = yield from commit(state, params, operation)
    except (Exception, CancelledError):
        with suppress(EosError):
            yield from discard(state)
        raise
    return ConfigureOutput(
        diff=difference, committed=True, pending_confirmation=committed.pending_confirmation, saved=committed.saved
    )
