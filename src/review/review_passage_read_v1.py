"""A passage's temporary read inputs; PostgreSQL and review commands still own truth."""
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
import base64
import json

from src.console_read_operations_v1 import require_document_store
from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError
from src.workflows.workflow_transaction_v1 import workflow_read_transaction
from src.request_diagnostics_v1 import diagnostic_phase

PREFIX = 'review-generation-v1:'


@dataclass(frozen=True)
class _ReviewInputs:
    envelope: dict
    objects: list
    bindings: list
    revision: str
    fragments: object
    pending_object_ids: frozenset[str] = field(default=frozenset(), kw_only=True)


@dataclass(frozen=True)
class ReviewDocumentInputs(_ReviewInputs):
    scope: Literal['document'] = field(default='document', init=False)


@dataclass(frozen=True)
class PassageContextChoice:
    """Display input, deliberately missing the fields of a reviewable object."""
    object_id: str
    text: str
    section_path: tuple
    object_type: str
    has_role: bool
    has_context_links: bool

    @classmethod
    def from_object(cls, obj):
        from src.vorming.source_reference_primitives_v1 import role_of, links_of
        return cls(str(obj['object_id']), (obj.get('content') or {}).get('clean_text') or '',
                   tuple((obj.get('structure') or {}).get('section_path') or []),
                   obj.get('object_type') or '', bool(role_of(obj)), bool(links_of(obj)))


@dataclass(frozen=True)
class ReviewPassageInputs(_ReviewInputs):
    source_available: bool
    choice_page: int = 0
    choice_total: int = 0
    choice_query: str = ''
    scope: Literal['passage'] = field(default='passage', init=False)
    document_assessment: Literal['not_evaluated'] = field(default='not_evaluated', init=False)
    context_choices: tuple[PassageContextChoice, ...] = ()


@dataclass(frozen=True)
class ReviewNavigationInputs:
    """Candidate selection only; no mutation token or document assessment."""
    envelope: dict
    objects: list
    bindings: list
    fragments: object
    pending_object_ids: frozenset[str] = frozenset()


class ReviewBindingReader(Protocol):
    """Use current objects only when omitted. Propagate failures, including storage errors."""

    def object_review_bindings(
        self, snapshot_id: str, /, *, objects: list[dict[str, Any]] | None = None
    ) -> list[dict[str, Any]]: ...


def read_review_bindings(
    console: ReviewBindingReader, snapshot_id: str, *, objects: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """An empty list is authoritative only after a successful read."""
    try:
        reader = console.object_review_bindings
    except AttributeError as exc:
        raise ConsoleError("workflow_review_unavailable") from exc
    try:
        bindings = reader(snapshot_id) if objects is None else reader(snapshot_id, objects=objects)
    except WorkflowReviewStoreError as exc:
        raise ConsoleError("workflow_review_unavailable") from exc
    if not isinstance(bindings, list):
        raise ConsoleError("workflow_review_unavailable")
    return bindings


def read_pending_review_ids(console, snapshot_id: str) -> frozenset[str]:
    """Only an explicit empty result means no annotations are pending."""
    try:
        reader = console.workflow_document_store.pending_annotation_review_objects
    except AttributeError as exc:
        raise ConsoleError('workflow_document_unavailable') from exc
    try:
        return frozenset(reader([snapshot_id])[snapshot_id])
    except (WorkflowDocumentStoreError, KeyError) as exc:
        raise ConsoleError('workflow_document_unavailable') from exc


def read_review_navigation(console, account, snapshot_id):
    """Use the existing verified card owner; qualify with the original rules.

    Optional/unprepared cards retain complete current navigation inputs. Never
    prepare storage during GET or turn unavailable input into an empty queue.
    """
    from src.workflows.review_card_inputs_postgres_v1 import capture_review_cards
    store = console.workflow_document_store
    try:
        with workflow_read_transaction(store) as con:
            captured = capture_review_cards(store, con, [snapshot_id])[snapshot_id]
            if 'unavailable' not in captured:
                envelope = captured['envelope']
                if ('reviewer' not in account.get('roles', [])
                        or account['account_id'] not in captured['reviewers']
                        or account['account_id'] not in envelope.get('named_reviewers', [])):
                    raise ConsoleError('reviewer_not_named_on_snapshot')
                bindings = console.workflow_review_store.read_bindings([snapshot_id]).get(snapshot_id, [])
                pending_ids = store.pending_annotation_review_objects([snapshot_id])[snapshot_id]
                return ReviewNavigationInputs(envelope, captured['objects'], bindings, captured['sources'], frozenset(pending_ids))
    except WorkflowDocumentStoreError as exc:
        if str(exc) != 'review_card_schema_unprepared':
            raise ConsoleError('workflow_document_unavailable') from exc
    except WorkflowReviewStoreError as exc:
        raise ConsoleError('workflow_review_unavailable') from exc
    return _read_review_navigation_fallback(console, account, snapshot_id)


@diagnostic_phase('review_capture')
def _read_review_navigation_fallback(console, account, snapshot_id):
    """Complete candidate inputs, without evaluating document formation.

    Card absence does not require loading historical processing evidence. The
    existing queue rules still qualify every current object against its exact
    bindings and source; the chosen passage gets its own authorized capture.
    """
    from src.review.revision_workflow import current_revisions
    from src.publication.publish_authorization_v1 import still_matches
    store = console.workflow_document_store
    try:
        with workflow_read_transaction(store):
            envelope, _generation = store.review_document_input(snapshot_id)
            if ('reviewer' not in account.get('roles', [])
                    or account['account_id'] not in envelope.get('named_reviewers', [])):
                raise ConsoleError('reviewer_not_named_on_snapshot')
            rows = store.review_document_window(snapshot_id)
            if rows is None:
                rows = store.list_document_objects(snapshot_id)
            bindings = console.workflow_review_store.read_bindings([snapshot_id]).get(snapshot_id, [])
            pending_ids = store.pending_annotation_review_objects([snapshot_id])[snapshot_id]
    except WorkflowDocumentStoreError as exc:
        if str(exc) == 'unknown_snapshot':
            raise ConsoleError('unknown_snapshot') from exc
        raise ConsoleError('workflow_document_unavailable') from exc
    except WorkflowReviewStoreError as exc:
        raise ConsoleError('workflow_review_unavailable') from exc
    objects = current_revisions(rows, snapshot_id=snapshot_id)
    by_id = {obj['object_id']: obj for obj in objects}
    bindings = [{**row, 'valid': bool(by_id.get(row.get('object_id')))
                 and still_matches(row, by_id[row['object_id']])} for row in bindings]
    fragments = console.review_source_fragments(snapshot_id, envelope=envelope)
    if fragments is not None:
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(fragments).fragments
    return ReviewNavigationInputs(envelope, objects, bindings, fragments, frozenset(pending_ids))


@diagnostic_phase('review_capture')
def read_review_document(console, account, snapshot_id, *, current_only=False, prepare_source_views=True):
    """Capture exact document inputs, excluding unused processing archives.

    Queue membership needs all current objects. Capture history only once so
    existing document/batch forms keep their ordinary objectset revision.
    Source work and hashing happen after the bounded SQL transaction closes.
    """
    from src.review.revision_workflow import current_revisions
    store = require_document_store(console)
    reads = console._document_reads()
    if reads is not None:
        reads.processing_inputs.pop(snapshot_id, None)
    try:
        with workflow_read_transaction(store):
            envelope, generation = store.review_document_input(snapshot_id)
            if ('reviewer' not in account.get('roles', [])
                    or account['account_id'] not in envelope.get('named_reviewers', [])):
                raise ConsoleError('reviewer_not_named_on_snapshot')
            if envelope['_review_check_formation'] and '_document_inputs' not in envelope:
                # Uncertain/open formation needs its complete captured evidence,
                # not another envelope generation fetched during rendering.
                envelope = store.formation_input(store.get_envelope(snapshot_id))
                if envelope is None:
                    raise WorkflowDocumentStoreError('unknown_snapshot')
                envelope['_review_check_formation'] = True
            if envelope['_review_check_formation'] and '_document_inputs' in envelope:
                envelope = store.processing_command_input(envelope)
            rows = store.review_document_window(snapshot_id) if current_only else None
            if rows is None:
                rows = store.list_document_objects(snapshot_id)
            bindings = console.workflow_review_store.read_bindings([snapshot_id]).get(snapshot_id, [])
            pending_ids = store.pending_annotation_review_objects([snapshot_id])[snapshot_id]
        if envelope['_review_check_formation'] and '_document_inputs' in envelope:
            # Immutable references were captured with objects/bindings. Read and
            # validate exactly those members outside the bounded SQL capture.
            envelope = store.formation_input(envelope)
    except WorkflowDocumentStoreError as exc:
        if str(exc) == 'unknown_snapshot':
            raise ConsoleError('unknown_snapshot') from exc
        raise ConsoleError('workflow_document_unavailable') from exc
    except WorkflowReviewStoreError as exc:
        raise ConsoleError('workflow_review_unavailable') from exc
    objects = current_revisions(rows, snapshot_id=snapshot_id)
    with diagnostic_phase('review_revision'):
        revision = _revision(snapshot_id, generation) if current_only else store.revision_for_rows(rows)
    reads = console._document_reads()
    if reads is not None:
        reads.envelopes[snapshot_id] = envelope
        if envelope['_review_check_formation']:
            reads.processing_inputs[snapshot_id] = envelope
        if not current_only:
            reads.objects[snapshot_id] = (rows, revision)
        reads.current_objects[snapshot_id] = objects
        reads.bindings[snapshot_id] = bindings
    from src.publication.publish_authorization_v1 import still_matches
    by_id = {obj['object_id']: obj for obj in objects}
    bindings = [{**row, 'valid': bool(by_id.get(row.get('object_id')))
                 and still_matches(row, by_id[row['object_id']])} for row in bindings]
    fragments = console.review_source_fragments(snapshot_id, envelope=envelope)
    # Structural navigation consumes the captured raw fragments, not content
    # materialisation. Do not reconstruct unused blocks on a legacy source.
    if fragments is not None and prepare_source_views:
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(fragments).fragments
    return ReviewDocumentInputs(envelope, objects, bindings, revision, fragments,
                                pending_object_ids=frozenset(pending_ids))


def _revision(snapshot_id, generation):
    return PREFIX + base64.urlsafe_b64encode(json.dumps([snapshot_id, generation]).encode()).decode()


def resolve_review_revision(console, snapshot_id, revision):
    """Translate a checked read generation to the kernel's unchanged CAS input.

    Existing writers advance the document revision; task-storage object writes
    also advance object_generation through the existing PG trigger.
    Capture generation and rows in one snapshot. Later writes are still rejected
    by the command's own objectset-token check, under its existing write lock.
    """
    if not revision.startswith(PREFIX):
        return revision
    try:
        if len(revision) > 512:
            raise ValueError()
        payload = json.loads(base64.b64decode(revision[len(PREFIX):], altchars=b'-_', validate=True))
        if not isinstance(payload, list) or len(payload) != 2:
            raise ValueError()
        identity, generation = payload
        if identity != snapshot_id or not isinstance(generation, str):
            raise ValueError()
        # Scan each counter once; form input must not enter a backtracking regex.
        document_revision, _, object_generation = generation.partition(':')
        if not document_revision.isdecimal() or not object_generation.isdecimal():
            raise ValueError()
        store = console.workflow_document_store
        with workflow_read_transaction(store):
            _envelope, current = store.review_document_input(snapshot_id)
            if current != generation:
                raise ValueError()
            rows = store.list_document_objects(snapshot_id)
        return store.revision_for_rows(rows)
    except (ValueError, TypeError, WorkflowDocumentStoreError) as exc:
        raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT) from exc


def _outgoing_ids(obj):
    ids = set()
    for key in ('proposed_knowledge_relations', 'confirmed_knowledge_relations', 'relations', 'confirmed_relations'):
        for edge in obj.get(key) or []:
            if isinstance(edge, dict) and edge.get('target_object_id'):
                ids.add(str(edge['target_object_id']))
    for edge in (obj.get('metadata') or {}).get('confirmed_source_context') or []:
        if isinstance(edge, dict) and edge.get('source_object_id'):
            ids.add(str(edge['source_object_id']))
    return ids


def read_review_passage(console, account, snapshot_id, object_id, *, context_target='',
                        choice_page=0, choice_query='', include_choices=False, context_targets=(),
                        include_document_context=False):
    """Capture the required connected context; never infer review permission."""
    store = console.workflow_document_store
    reads = console._document_reads()
    if reads is not None:
        reads.processing_inputs.pop(snapshot_id, None)
    try:
        with workflow_read_transaction(store):
            envelope, generation = store.review_document_input(snapshot_id)
            if ('reviewer' not in account.get('roles', [])
                    or account['account_id'] not in envelope.get('named_reviewers', [])):
                raise ConsoleError('reviewer_not_named_on_snapshot')
            pending = {object_id, *([context_target] if context_target else [])}
            pending.update(context_targets)
            headings = set(store.review_heading_ids(snapshot_id))
            context_choices, choice_total = (), 0
            if include_choices:
                choice_page = max(choice_page, 1)
                choices, choice_total = store.review_choice_ids(snapshot_id, object_id,
                    query=choice_query, page=choice_page)
                context_choices = store.review_context_choices(snapshot_id, choices)
            seen, objects = set(), []
            while pending:
                seen.update(pending)
                loaded = store.review_object_histories(snapshot_id, sorted(pending))
                objects.extend(loaded)
                blocks = [span['block_id'] for obj in loaded
                          if (obj.get('metadata') or {}).get('source_accountability')
                          for span in ((obj.get('metadata') or {}).get('semantic_passage') or {}).get('spans', [])
                          if isinstance(span, dict) and 'block_id' in span]
                outgoing = set().union(*(_outgoing_ids(obj) for obj in loaded)) if loaded else set()
                pending = (outgoing | set(store.review_neighbor_ids(snapshot_id, sorted(pending), blocks))) - seen
            # Parent/TOC disambiguation needs current headings. Merely offering
            # a heading or picker row never expands its knowledge component.
            display_headings = headings - seen
            if display_headings:
                objects.extend(store.review_object_histories(snapshot_id, sorted(display_headings)))
                seen.update(display_headings)
            if not any(obj['object_id'] == object_id for obj in objects):
                raise ConsoleError('unknown_object')
            bindings = console.workflow_review_store.read_bindings([snapshot_id], object_ids=sorted(seen)).get(snapshot_id, [])
            pending_ids = store.pending_annotation_review_objects([snapshot_id])[snapshot_id]
    except WorkflowDocumentStoreError as exc:
        if str(exc) == 'unknown_snapshot':
            raise ConsoleError('unknown_snapshot') from exc
        raise ConsoleError('workflow_document_unavailable') from exc
    except WorkflowReviewStoreError as exc:
        raise ConsoleError('workflow_review_unavailable') from exc
    # All source I/O and rendering occur after the bounded SQL capture closes.
    reads = console._document_reads()
    if reads is not None:
        reads.envelopes[snapshot_id] = envelope
    from src.publication.publish_authorization_v1 import still_matches
    by_id = {obj['object_id']: obj for obj in objects}
    bindings = [{**row, 'valid': bool(by_id.get(row.get('object_id')))
                 and still_matches(row, by_id[row['object_id']])} for row in bindings]
    source_options = {}
    if include_document_context:
        source_options['display_target'] = by_id[object_id]
    fragments = console.review_source_fragments(snapshot_id, envelope=envelope, objects=objects, **source_options)
    if fragments is not None:
        from src.vorming.source_reconstruction_v1 import review_source_window
        from src.vorming.prepared_source_views_v1 import prepare
        fragments = prepare(review_source_window(fragments, objects)).fragments
    try:
        from src.review.open_original_v1 import open_source_passage, OpenOriginalError
        from src.vorming.prepared_source_views_v1 import ReadSource
        if isinstance(getattr(fragments, 'root', None), ReadSource):
            _, frozen = console._verified_source_bytes(envelope, cache_recovery=False)
        else:
            _, frozen = console._verified_source_bytes(envelope)
        open_source_passage(freeze_bytes=frozen, content_kind=envelope['content_kind'], locator=None,
                            object_record=by_id[object_id])
        available = True
    except (ConsoleError, OpenOriginalError):
        available = False
    return ReviewPassageInputs(envelope, objects, bindings, _revision(snapshot_id, generation), fragments,
                              available, choice_page, choice_total, choice_query,
                              context_choices=context_choices, pending_object_ids=frozenset(pending_ids))
