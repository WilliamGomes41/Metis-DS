"""Request-local PostgreSQL transaction boundary for workflow stores.

Workflow stores keep their existing APIs. When a shared transaction is active,
participant stores borrow one psycopg connection so their nested transactions
become savepoints inside one outer transaction. Outside that boundary every
store keeps its normal independent connection behavior.
"""
from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator


_ACTIVE_CONNECTION: ContextVar[Any | None] = ContextVar(
    "metis_workflow_transaction_connection", default=None
)
_FORBID_IO: ContextVar[bool] = ContextVar('workflow_preparation_forbid_io', default=False)


@contextmanager
def without_workflow_io():
    """Pure captured preparation must never acquire an accidental SQL lock."""
    token = _FORBID_IO.set(True)
    try:
        yield
    finally:
        _FORBID_IO.reset(token)


def _require_io():
    if _FORBID_IO.get():
        raise WorkflowTransactionError('workflow_io_during_review_preparation')


def workflow_transaction_active() -> bool:
    """Whether a caller owns an outer transaction that has not committed yet."""
    return _ACTIVE_CONNECTION.get() is not None


def workflow_transaction_connection():
    """Identity of the native transaction owner, for nested audit ownership."""
    return _ACTIVE_CONNECTION.get()


class WorkflowTransactionError(RuntimeError):
    """Fail-closed workflow transaction configuration error."""


class _BorrowedConnection:
    """Connection facade whose context manager does not close the shared owner."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def __enter__(self) -> Any:
        return self._connection

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


def _config_identity(store: Any) -> tuple[Any, ...]:
    config = getattr(store, "config", None)
    if config is None:
        raise WorkflowTransactionError("workflow_transaction_config_missing")
    return (
        getattr(config, "dsn", None),
        getattr(config, "host", None),
        getattr(config, "database", None),
        getattr(config, "user", None),
        getattr(config, "tenant_id", None),
    )


def bind_workflow_stores(*stores: Any) -> None:
    """Bind stores to the request-local connection without changing normal use."""
    participants = [store for store in stores if store is not None]
    if not participants:
        raise WorkflowTransactionError("workflow_transaction_store_missing")
    expected = _config_identity(participants[0])
    if any(_config_identity(store) != expected for store in participants[1:]):
        raise WorkflowTransactionError("workflow_transaction_database_mismatch")

    if any(not callable(getattr(store, "open_independent_connection", None)) for store in participants):
        raise WorkflowTransactionError("workflow_transaction_connection_opener_missing")
    for store in participants:
        store.workflow_transactions_enabled = True


def workflow_store_connection(
    open_independent_connection: Callable[[], Any], *, participates: bool,
) -> Any:
    """Open a store connection or borrow the current transaction's connection."""
    if participates:
        _require_io()
        shared = _ACTIVE_CONNECTION.get()
        if shared is not None:
            return _BorrowedConnection(shared)
    return open_independent_connection()


@contextmanager
def session_lock_for_digest(open_independent_connection: Callable[[], Any], digest: str) -> Iterator[Any]:
    """Serialize work across short transactions on a dedicated PostgreSQL session."""
    _require_io()
    # Keep the original 60-bit key so concurrent versions take the same lock.
    key = int(digest[:15], 16)
    with open_independent_connection() as connection:
        connection.autocommit = True
        connection.execute("SELECT pg_advisory_lock(%s)", (key,))
        yield connection
        # On failure, closing the session releases the lock without risking
        # a second SQL error masking the original exception.
        connection.execute("SELECT pg_advisory_unlock(%s)", (key,))


@contextmanager
def connected_workflow_transaction(owner: Any) -> Iterator[AbstractContextManager[Any]]:
    """Reserve the connection now. Its transaction starts when the caller enters it."""
    _require_io()
    if not getattr(owner, "workflow_transactions_enabled", False):
        bind_workflow_stores(owner)

    existing = _ACTIVE_CONNECTION.get()
    if existing is not None:
        yield _bound_transaction(existing)
        return
    with owner.open_independent_connection() as connection:
        yield _bound_transaction(connection)


@contextmanager
def _bound_transaction(connection: Any) -> Iterator[Any]:
    token = _ACTIVE_CONNECTION.set(connection)
    try:
        with connection.transaction():
            yield connection
    finally:
        _ACTIVE_CONNECTION.reset(token)


@contextmanager
def workflow_transaction(owner: Any) -> Iterator[Any]:
    """Run all bound workflow-store writes in one outer PostgreSQL transaction."""
    with connected_workflow_transaction(owner) as transaction, transaction as connection:
        yield connection


@contextmanager
def workflow_read_transaction(owner: Any) -> Iterator[Any]:
    """A bounded pure operation, using the existing participant connection binding.

    No file, network, Blob or telemetry I/O and no unbounded Python computation
    may run inside this transaction. Capture database inputs, close it, then
    reconstruct sources, process external evidence and render.

    Authorization that requires row locks runs before this boundary. Never promote
    an enclosing command to read-only or weaken an existing transaction's isolation.
    """
    if workflow_transaction_active():
        raise WorkflowTransactionError("workflow_read_requires_independent_transaction")
    with workflow_transaction(owner) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        connection.execute("SET LOCAL statement_timeout='5s'")
        connection.execute("SET LOCAL idle_in_transaction_session_timeout='5s'")
        yield connection
