from dataclasses import dataclass


@dataclass(frozen=True)
class CommitAttempt:
    """A commit that may have reached EOS if the connection lost the reply."""

    session: str
    checkpoint: str
    save: bool


@dataclass
class OperationState:
    """Configuration session and checkpoint ownership for one open connection."""

    candidate: str | None = None
    checkpoint: str | None = None
    pending: str | None = None
    save_on_confirm: bool = False
    commit_attempt: CommitAttempt | None = None
