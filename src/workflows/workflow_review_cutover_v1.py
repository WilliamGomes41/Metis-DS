"""PostgreSQL review authority with disposable in-process views."""
from __future__ import annotations

import logging
import threading
from collections import deque
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from typing import Any, Iterator, Protocol

from src.operations_console_v1 import ConsoleError, POSTGRES_WORKFLOW_AUTHORITY_REQUIRED
from src.publication.publish_authorization_v1 import current_review_bindings
from src.request_diagnostics_v1 import diagnostic_phase
from src.review.review_command_state_v1 import active_review_command, review_bindings_view
from src.review.review_ledger import buffer_events, register_backend
from src.workflows import workflow_remaining_cutover_v1
from src.workflows.workflow_review_postgres_v1 import (
    PostgresWorkflowReviewStore,
    WorkflowReviewStoreError,
)
from src.workflows.store_command_v1 import (
    StoreCommand,
    active_store_command,
    close_store_command,
    open_store_command,
    owned_store_command,
)
from src.workflows.workflow_transaction_v1 import (
    WorkflowTransactionError, _config_identity, workflow_transaction, workflow_transaction_active,
)


def _event_buffer(command: StoreCommand, buffered: bool):
    if not buffered:
        return nullcontext()
    if command.audit_store is not None:
        return command.audit_store.buffered()
    return buffer_events(command.owner._ledger_path)


REVIEW_STORE_REQUIRED_FOR_DOCUMENT_STORE = "workflow_review_store_required_for_document_store"
_REFRESH_WARNED_ATTR = "_metis_review_refresh_warned"
# Fallback for exceptions that reject attributes: identity match against the
# most recent ones; holding the objects keeps their id() from being reused.
_refresh_warned_fallback: deque[BaseException] = deque(maxlen=32)
_refresh_warned_fallback_lock = threading.Lock()


def _refresh_warning_already_logged(original: BaseException) -> bool:
    """Return True when a refresh warning was already logged for this fault.

    Follows explicit wrapping (``raise ... from``) so a wrapped original counts
    as the same fault. Marks ``original`` otherwise; NOOIT raises.
    """
    seen: set[int] = set()
    current: BaseException | None = original
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, _REFRESH_WARNED_ATTR, False):
            return True
        with _refresh_warned_fallback_lock:
            if any(item is current for item in _refresh_warned_fallback):
                return True
        current = current.__cause__
    try:
        setattr(original, _REFRESH_WARNED_ATTR, True)
    except Exception:
        with _refresh_warned_fallback_lock:
            _refresh_warned_fallback.append(original)
    return False


class _AuditSchema(Protocol):
    def verify_remaining_schema(self) -> None: ...


class _IdentitySchema(Protocol):
    def verify_schema(self) -> None: ...


@diagnostic_phase("review_bindings")
def _project_review_bindings(console, snapshot_id, objects, bindings):
    console._envelope(snapshot_id)
    if objects is None:
        objects = console._read_current_objects(snapshot_id)
    if bindings is None:
        bindings = review_bindings_view(console).get(snapshot_id, [])
    return current_review_bindings(objects, bindings)


class _PostgresWorkflowReviewMixin:
    workflow_review_store: PostgresWorkflowReviewStore
    workflow_remaining_store: _AuditSchema
    prior_object_audit_history = workflow_remaining_cutover_v1.prior_object_audit_history
    _local_ledger_has_release = workflow_remaining_cutover_v1.local_ledger_has_release

    def _require_review_store_configured(self) -> PostgresWorkflowReviewStore:
        """Naad C (#665): documents writes need a PG review store on the same database (compared only, NOOIT logged)."""
        if not isinstance(self, _PostgresWorkflowReviewMixin):
            raise RuntimeError(REVIEW_STORE_REQUIRED_FOR_DOCUMENT_STORE)
        review_store = getattr(self, "workflow_review_store", None)
        try:
            same_database = isinstance(review_store, PostgresWorkflowReviewStore) and _config_identity(
                review_store) == _config_identity(self.workflow_document_store)
        except WorkflowTransactionError:
            same_database = False
        if not same_database:
            raise RuntimeError(REVIEW_STORE_REQUIRED_FOR_DOCUMENT_STORE)
        return review_store

    def _bind_review_stores(
        self,
        *,
        workflow_review_store: PostgresWorkflowReviewStore,
        workflow_remaining_store: _AuditSchema,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.workflow_review_store = workflow_review_store
        self.workflow_remaining_store = workflow_remaining_store
        self._require_review_store_configured()
        return kwargs

    def _start_review_runtime(self) -> None:
        self._refresh_review_runtime()
        register_backend(self._ledger_path, self.workflow_review_store)

    def _verify_workflow_schemas(self, *, workflow_identity_store: _IdentitySchema, **_: Any) -> None:
        """Check each workflow authority once, before runtime or ledger creation."""
        if self.workflow_remaining_store is None or workflow_identity_store is None:
            raise RuntimeError(POSTGRES_WORKFLOW_AUTHORITY_REQUIRED)
        workflow_identity_store.verify_schema()
        self.workflow_document_store.verify_cutover_schema()
        self.workflow_review_store.verify_review_schema()
        self.workflow_remaining_store.verify_remaining_schema()

    def _refresh_review_runtime(self) -> dict[str, list[dict[str, Any]]]:
        """Refresh disposable bindings from the PostgreSQL authority."""
        self._bindings = self.workflow_review_store.read_bindings()
        self._bindings_baseline = deepcopy(self._bindings)
        return self._bindings

    @staticmethod
    def _changed_binding_snapshots(
        before: dict[str, list[dict[str, Any]]],
        after: dict[str, list[dict[str, Any]]],
    ) -> set[str]:
        keys = set(before) | set(after)
        return {snapshot_id for snapshot_id in keys if before.get(snapshot_id, []) != after.get(snapshot_id, [])}

    def _persist_binding_changes(
        self,
        before: dict[str, list[dict[str, Any]]],
        after: dict[str, list[dict[str, Any]]],
    ) -> None:
        for snapshot_id in sorted(self._changed_binding_snapshots(before, after)):
            self.workflow_review_store.replace_snapshot_bindings(snapshot_id, list(after.get(snapshot_id, [])))

    def _save_bindings(self) -> None:
        payload = getattr(self, "_prepared_bindings", None)
        source = self._bindings if payload is None else payload
        baseline = deepcopy(self._bindings_baseline)
        try:
            self._persist_binding_changes(baseline, source)
            current = self.workflow_review_store.read_bindings()
        except WorkflowReviewStoreError as exc:
            raise ConsoleError("workflow_review_write_failed") from exc
        self._bindings = current
        self._bindings_baseline = deepcopy(current)

    def _reload_store_locked(self) -> None:
        prepared = active_review_command(self)
        if prepared is not None and prepared.preparing:
            return
        command = owned_store_command(self)
        if command is not None and command.fresh:
            # #678 U1: the owner reloaded under the store lock; the command keeps
            # the in-process maps current, participants MAG NIET reload.
            return
        super()._reload_store_locked()
        try:
            self._bindings = self.workflow_review_store.read_bindings()
        except WorkflowReviewStoreError as exc:
            raise ConsoleError("workflow_review_unavailable", str(exc)) from exc
        self._bindings_baseline = deepcopy(self._bindings)
        if command is not None:
            command.fresh = True

    def object_review_bindings(self, snapshot_id: str, *, objects=None) -> list[dict[str, Any]]:
        """Own read bindings per operation; command maps refresh only on commands."""
        command = active_review_command(self, snapshot_id)
        if command is not None:
            return _project_review_bindings(self, snapshot_id, objects, deepcopy(command.bindings))
        reads = self._document_reads()
        try:
            if reads is not None:
                if snapshot_id not in reads.bindings:
                    reads.bindings[snapshot_id] = self.workflow_review_store.read_bindings([snapshot_id]).get(snapshot_id, [])
                return _project_review_bindings(self, snapshot_id, objects, reads.bindings[snapshot_id])
            current = self.workflow_review_store.read_bindings()
        except WorkflowReviewStoreError as exc:
            raise ConsoleError("workflow_review_unavailable", str(exc)) from exc
        return _project_review_bindings(self, snapshot_id, objects, current.get(snapshot_id, []))

    def _refresh_after_rollback(self, snapshot_id: str | None, original: BaseException) -> None:
        """Refresh disposable process views from PostgreSQL after a native rollback.

        Reads only PostgreSQL, updates only process state, and
        runs under the re-entrant store lock so a stale read never replaces a
        concurrent writer's process view. NOOIT write workflow.* here.
        """
        try:
            with self._store_write_lock():
                self._refresh_review_runtime()
                self._bindings_baseline = deepcopy(self._bindings)
                self.refresh_workflow_documents()
                if snapshot_id:
                    self.refresh_objects_expected_revision(snapshot_id)
        except Exception as refresh_exc:
            # Log once per original exception, even through nested boundaries.
            if _refresh_warning_already_logged(original):
                return
            # Codes, ids and error types only: no text, corrections or actors.
            logging.getLogger(__name__).warning(
                "review_rollback_refresh_failed snapshot_id=%s error_code=%s refresh_error_type=%s",
                snapshot_id or "",
                getattr(original, "code", None) or type(original).__name__,
                type(refresh_exc).__name__,
            )

    def _store_command_applies(self) -> bool:
        """Whether this boundary owns or joins a Storeopdracht (#678).

        False only on the compatibility path: a raw ``workflow_transaction``
        that no command owns (publish, heading batch, ...) keeps the pre-#678
        nested behavior until that owner is migrated; reprocessing refuses it
        (#708). A command of another console is refused before any lock or write.
        """
        command = active_store_command()
        if command is not None:
            if command.owner is not self:
                raise ConsoleError("store_command_foreign_owner")
            return True
        return not workflow_transaction_active()

    def _lock_document_row(self, connection: Any, snapshot_id: str) -> None:
        row = connection.execute(
            "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE",
            (snapshot_id,),
        ).fetchone()
        if row is None:
            raise ConsoleError("unknown_snapshot")

    @contextmanager
    def _store_command(
        self, snapshot_id: str | None, *, lock_row: bool = False, buffered: bool = True,
        audit_store: PostgresWorkflowReviewStore | None = None,
    ) -> Iterator[StoreCommand]:
        """Own or join the Storeopdracht for one durable command.

        Owner: store lock, one transaction, one reload; after rollback refresh
        the disposable process view from PostgreSQL. Participants own a savepoint
        and an event-buffer level only.
        """
        from src.console_read_snapshot_v1 import detached_document_reads
        with detached_document_reads():
            if audit_store is not None and audit_store is not self.workflow_review_store:
                raise ConsoleError("store_command_foreign_owner")
            command = owned_store_command(self)
            if command is not None:
                if audit_store is not None and audit_store is not command.audit_store:
                    raise ConsoleError("store_command_foreign_owner")
                with self._join_store_command(command, snapshot_id, lock_row=lock_row, buffered=buffered):
                    yield command
                return
            with self._store_write_lock():
                command, token = open_store_command(self, audit_store=audit_store)
                try:
                    with diagnostic_phase("store_transaction"), \
                            workflow_transaction(self.workflow_review_store) as connection:
                        self.workflow_review_store._lock_authorizations(connection)
                        if lock_row and snapshot_id:
                            self._lock_document_row(connection, snapshot_id)
                        self._reload_store_locked()
                        with _event_buffer(command, buffered):
                            yield command
                        if command.poisoned:
                            # A caught participant fault left unverified process state.
                            raise ConsoleError("store_command_participant_refresh_failed")
                except BaseException as exc:
                    close_store_command(token)
                    self._refresh_after_rollback(snapshot_id, exc)
                    raise
                close_store_command(token)

    @contextmanager
    def _join_store_command(
        self, command: StoreCommand, snapshot_id: str | None, *, lock_row: bool, buffered: bool,
    ) -> Iterator[None]:
        try:
            with workflow_transaction(self.workflow_review_store) as connection:
                if lock_row and snapshot_id:
                    self._lock_document_row(connection, snapshot_id)
                with _event_buffer(command, buffered):
                    yield
        except BaseException:
            # The savepoint rolled this level back: drop its ledger lines and
            # refresh process state from the transaction's own view (reads only).
            if not self._refresh_runtime_in_command(snapshot_id):
                command.poisoned = True
            raise

    def _refresh_runtime_in_command(self, snapshot_id: str | None) -> bool:
        """Re-read in-process maps inside the open command. NOOIT a disk write; U4.

        Returns False when the refresh failed; the owner then rolls back.
        """
        try:
            self._bindings = self.workflow_review_store.read_bindings()
            self._bindings_baseline = deepcopy(self._bindings)
            self.refresh_workflow_documents()
            if snapshot_id:
                self.refresh_objects_expected_revision(snapshot_id)
        except Exception as refresh_exc:
            logging.getLogger(__name__).warning(
                "store_command_participant_refresh_failed snapshot_id=%s error_type=%s",
                snapshot_id or "", type(refresh_exc).__name__,
            )
            return False
        return True

    def _recover_after_failed_correction(self) -> None:
        # The Storeopdracht owner already rolled back and refreshed (#678 U4).
        # NOOIT raise here: this runs while the original error propagates.
        if active_store_command() is not None or not workflow_transaction_active():
            return
        super()._recover_after_failed_correction()

    def _commit_prepared_store(
        self,
        *,
        envelopes: dict[str, Any] | None = None,
        bindings: dict[str, Any] | None = None,
        objects: tuple[str, list[dict[str, Any]]] | None = None,
        expected_revision: str | None = None,
        ledger_fn: Any | None = None,
        snapshot_id: str | None = None,
        review_card_preparation=None,
        formation_activation_ref=None,
        document_storage_admission=False,
    ) -> None:
        sid = snapshot_id or (objects[0] if objects is not None else None)
        command = active_review_command(self, sid)
        if command is not None:
            if review_card_preparation is not None or formation_activation_ref is not None or document_storage_admission:
                raise ConsoleError("review_card_preparation_not_a_review_command")
            command.stage(
                envelopes=envelopes, bindings=bindings, objects=objects,
                expected_revision=expected_revision, ledger_fn=ledger_fn,
                snapshot_id=snapshot_id,
            )
            return

        def write_document_state(*, refresh_bindings: bool = False) -> None:
            self._write_prepared_document_state(
                envelopes=envelopes,
                bindings=bindings,
                objects=objects,
                expected_revision=expected_revision,
                ledger_fn=ledger_fn,
                snapshot_id=snapshot_id,
                review_card_preparation=review_card_preparation,
                formation_activation_ref=formation_activation_ref,
                document_storage_admission=document_storage_admission,
            )
            if refresh_bindings and bindings is not None:
                current = self.workflow_review_store.read_bindings()
                self._bindings = current
                self._bindings_baseline = deepcopy(current)

        if sid is not None and getattr(self._objects_tls, "heading_batch_snapshot", None) == sid:
            # The batch owns native rollback, including the final commit.
            write_document_state()
            return
        if self._store_command_applies():
            try:
                with self._store_command(sid):
                    write_document_state(refresh_bindings=True)
            except WorkflowReviewStoreError as exc:
                # #665 V-b: codes only, NOOIT store text.
                raise ConsoleError("workflow_review_write_failed") from exc
            return
        with self._store_write_lock():
            self._reload_store_locked()
            try:
                with workflow_transaction(self.workflow_review_store):
                    with buffer_events(self._ledger_path):
                        write_document_state(refresh_bindings=True)
            except WorkflowReviewStoreError as exc:
                self._refresh_after_rollback(sid, exc)
                raise ConsoleError("workflow_review_write_failed") from exc
            except Exception as exc:
                if isinstance(exc, ConsoleError) and exc.code == "snapshot_object_write_conflict":
                    self._refresh_review_runtime()
                    self._bindings_baseline = deepcopy(self._bindings)
                    raise
                self._refresh_after_rollback(sid, exc)
                raise
