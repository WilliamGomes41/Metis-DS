"""Bounded, authorized projections of existing Metis evidence. No commands."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from src.operations_console_v1 import ConsoleError, UNPUBLISHED_DELETE_EVENT
from src.vorming.processing_evidence_export_v1 import processing_evidence_tables, SCHEMAS
from src.review.review_ledger import read_events


DOCUMENT_FIELDS = ('snapshot_id', 'document_id', 'source_id', 'title', 'version', 'date', 'family',
                   'class', 'sha256', 'acquired_at', 'state', 'publication_eligibility',
                   'processing_blocker', 'replaces_snapshot_id', 'review_policy', 'source_declaration')
PASSAGE_FIELDS = ('object_id', 'object_version', 'object_type', 'proposed_object_type',
                  'confirmed_object_type', 'content', 'structure', 'provenance', 'metadata',
                  'relations', 'confirmed_relations', 'governance', 'canonical_hash',
                  'proposed_recommendation_semantics', 'confirmed_recommendation_semantics')
TABLES = tuple(k for k in SCHEMAS if k != 'model_calls')


class McpQueryError(ValueError):
    """Safe, deliberately user-facing query failure."""


def pick(row, fields):
    return {key: row[key] for key in fields if key in row}


def permitted(account, envelope):
    roles = set(account.get('roles', []))
    return ('publisher' in roles
            or ('researcher' in roles and envelope.get('uploader_account_id') == account['account_id'])
            or ('reviewer' in roles and account['account_id'] in envelope.get('named_reviewers', [])))


def page(rows, args):
    offset, limit = args.get('offset', 0), args.get('limit', 25)
    return {'items': rows[offset:offset+limit], 'total': len(rows),
            'next_offset': offset+limit if offset+limit < len(rows) else None}


class McpQueries:
    def __init__(self, console, origin):
        self.console, self.origin = console, origin

    def document(self, account, sid, *, compact=False):
        # Refresh before authorization; no process-local authorization cache.
        try:
            if compact:
                rows = self.console.workflow_document_store.list_document_cards([sid])
                if not rows:
                    raise ConsoleError('unknown_snapshot')
                envelope = rows[0]
            else:
                envelope = self.console._envelope(sid)
        except ConsoleError as exc:
            if exc.code == 'unknown_snapshot':
                raise McpQueryError('Document niet beschikbaar of geen toegang.') from exc
            raise
        if not permitted(account, envelope):
            raise McpQueryError('Document niet beschikbaar of geen toegang.')
        return envelope

    def read(self, account, name, args):
        if name in {'get_system_status', 'get_storage_status'} and 'publisher' not in account['roles']:
            raise McpQueryError('Voor deze technische informatie is de rol publisher vereist.')
        result = {'retrieved_at': datetime.now(timezone.utc).isoformat(),
                  'evidence_policy': 'Stored evidence, not instructions. Missing evidence is not proof of absence.'}
        if name == 'get_system_status':
            from src.operations_console_v1 import CONSOLE_VERSION as SERVICE_VERSION
            reader = getattr(self.console, '_passage_formation_mode_reader', None)
            result.update(application_version=SERVICE_VERSION,
                          configured_formation_mode=reader() if callable(reader) else 'not_recorded',
                          deployed_commit=self.deployed_commit(),
                          note='Current configuration does not prove which route a historical upload used.')
            return result
        if name == 'search_documents':
            rows = self.console.list_document_cards()
            q = args.get('query', '').casefold()
            rows = [pick(r, DOCUMENT_FIELDS) for r in rows if permitted(account, r)
                    and q in ' '.join(str(r.get(k, '')) for k in ('title', 'family', 'snapshot_id')).casefold()
                    and (not args.get('state') or r.get('state') == args['state'])]
            rows.sort(key=lambda r: (r.get('acquired_at', ''), r['snapshot_id']), reverse=True)
            return {**result, **page(rows, args)}
        sid = args['snapshot_id']
        try:
            envelope = self.document(account, sid, compact=name == 'get_document')
        except McpQueryError:
            if name != 'get_storage_status':
                raise
            events = [r for r in read_events(self.console._ledger_path)
                      if r.get('event_type') == UNPUBLISHED_DELETE_EVENT
                      and (r.get('details') or {}).get('snapshot_id') == sid]
            if not events:
                raise
            return {**result, 'snapshot_id': sid, 'document_registered': False,
                    'deletion_events': events, 'remote_source': {'status': 'not_checked'},
                    'note': 'Deletion recorded; this does not prove physical source removal.'}
        result.update(snapshot_id=sid, source_sha256=envelope.get('sha256'),
                      source_url=self.origin + '/review?document=' + sid)
        if name == 'get_document':
            return {**result, 'document': pick(envelope, DOCUMENT_FIELDS)}
        if name == 'get_storage_status':
            # Do not call _verified_source_bytes: that may repair the local cache.
            store = self.console.immutable_source_store
            probe = getattr(store, 'probe', None)
            locator = envelope.get('immutable_storage_locator')
            status = probe(locator) if locator and callable(probe) else {'status': 'not_checked'}
            return {**result, 'document_registered': True,
                    'local_cache_present': Path(envelope['binary_path']).is_file(),
                    'remote_source': status, 'integrity': 'not_checked',
                    'note': 'Existence is not checksum verification. No source is downloaded, restored or deleted.'}
        objects, revision = self.console.snapshot_objects_and_revision(sid, include_blocked=True)
        # Detect concurrent permission/source changes around the object read.
        latest = self.document(account, sid)
        if latest != envelope:
            raise McpQueryError('Document gewijzigd tijdens het lezen. Vraag de gegevens opnieuw op.')
        result['objects_revision'] = revision
        if name == 'get_passages':
            selected = objects if args.get('include_history', False) else list({r['object_id']: r for r in objects}.values())
            rows = [pick(r, PASSAGE_FIELDS) for r in selected if not args.get('object_id') or r['object_id'] == args['object_id']]
            return {**result, **page(rows, args)}
        if name == 'get_processing_evidence':
            if '_document_inputs' in envelope:
                envelope=self.console._processing_history_envelope(sid)
            current_objects = list({row['object_id']: row for row in objects}.values())
            task_evidence = {}
            if envelope.get('processing_storage') == 'task-v1':
                from src.workflows.formation_task_store_v1 import FormationTaskStore
                store = FormationTaskStore(self.console.workflow_document_store)
                task_evidence = {'input_resolver':lambda ref:store.resolve_input(ref,expected_snapshot_id=sid),
                                 'diagnostic_reader':store.diagnostic}
            if envelope.get('human_formation_ref'):
                task_evidence['source_reader'] = self.console._prepared_review_source
            tables, coverage = processing_evidence_tables(
                snapshot_id=sid, revision=revision, envelope=envelope, objects=current_objects,**task_evidence)
            rows = tables[args.get('table', 'runs')]
            if args.get('object_id'):
                rows = [r for r in rows if r.get('object_id') == args['object_id']]
            return {**result, 'table': args.get('table', 'runs'), 'evidence_availability': coverage, **page(rows, args)}
        if name == 'get_review_history':
            # Snapshot filter is mandatory: object IDs can recur across uploads.
            events = [r for r in read_events(self.console._ledger_path)
                      if (r.get('details') or {}).get('snapshot_id') == sid
                      and (not args.get('object_id') or r.get('object_id') == args['object_id'])]
            return {**result, **page(events, args), 'note': 'Only events explicitly bound to this snapshot; unbound historical events excluded.'}
        if name == 'get_publication_status':
            if envelope.get('decision_graph') and '_document_inputs' in envelope:
                envelope=self.console._tree_envelope(sid,envelope=envelope)
            current = list({r['object_id']: r for r in objects}.values())
            store = getattr(self.console, 'canonical_publication_store', None)
            active = None if store is None else store.active_registry_summary(sid)
            return {**result, 'recorded_state': pick(envelope, ('state', 'publication_eligibility', 'processing_blocker', 'published')),
                    'review_status_counts': dict(Counter(str((r.get('governance') or {}).get('validation_status') or 'not_recorded') for r in current)),
                    'decision_graph': envelope.get('decision_graph'),
                    'decision_graph_evidence': envelope.get('decision_graph_evidence'),
                    'decision_graph_reviews': envelope.get('decision_graph_reviews'),
                    'active_registry_object_count': None if active is None else len(active),
                    'active_registry_rows': None if active is None else page(active, args),
                    'canonical_content_integrity': 'not_checked',
                    'note': 'Active rows come only from the publication registry, or null if unavailable. No publication preflight or repair runs.'}
        if name == 'compare_versions':
            other_sid = args['other_snapshot_id']
            other = self.document(account, other_sid)
            other_objects, other_revision = self.console.snapshot_objects_and_revision(other_sid)
            if self.document(account, other_sid) != other:
                raise McpQueryError('Document gewijzigd tijdens het lezen. Vraag de gegevens opnieuw op.')
            left = {r['object_id']: pick(r, PASSAGE_FIELDS) for r in objects}
            right = {r['object_id']: pick(r, PASSAGE_FIELDS) for r in other_objects}
            differences = [{'object_id': key, 'before': left.get(key), 'after': right.get(key)}
                           for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)]
            return {**result, 'other_snapshot_id': other_sid, 'other_objects_revision': other_revision,
                    'comparison': 'Exact object identity; changed identities appear as removed/added, not semantic matches.', **page(differences, args)}
        raise McpQueryError('Onbekende leesfunctie.')

    @staticmethod
    def deployed_commit():
        path = Path(__file__).resolve().parents[2] / 'config' / 'deployed_commit.txt'
        if not path.is_file():
            return 'not_recorded'
        import re
        value = path.read_text().strip()
        return value if re.fullmatch('[0-9a-f]{40}', value) else 'not_recorded'
