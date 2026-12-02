"""Read human statements, activated objects and current registry membership for one cohort."""
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock

from src.settings import workprocess_publication_v1 as publication

from src.integrity_kernel import stable_hash
from src.settings.quality_metrics_app_v1 import (ASSIGNED_DOCUMENT, REVIEWERS_CONSISTENT, QualityViewError,
                                                current_quality_scope, quality_store)
from src.settings.quality_metrics_store_v1 import calculation_key
from src.workflows.revision_frontiers_postgres_v1 import OBJECT_EPOCH_DIGEST_SQL
from src.workflows.workflow_transaction_v1 import workflow_read_transaction

VERSION = 'annotation-workprocess-v1'
LABELS = {'statements': 'Uitspraken', 'built': 'Gebouwde KO’s', 'published': 'Waarvan gepubliceerd'}


def _cohort(con, actor, filters):
    # The same assignments as the quality report. Both representations must agree before release.
    clauses = ["d.class <> 'beslisboom'", ASSIGNED_DOCUMENT]
    for key, predicate in (('kind', 'd.content_kind=%(kind)s'), ('ingest', 'd.ingest_kind=%(ingest)s'),
                           ('from', "(d.acquired_at AT TIME ZONE 'UTC')::date >= %(from)s::date"),
                           ('to', "(d.acquired_at AT TIME ZONE 'UTC')::date <= %(to)s::date")):
        if filters.get(key):
            clauses.append(predicate)
    if filters.get('route') and filters['route'] != 'human_annotation':
        # The three counts apply exclusively to the human prose annotation route.
        return []
    rows = con.execute(f"""
        SELECT d.snapshot_id, d.title, d.source_version AS version, d.working_revision_id,
               d.source_sha256, d.revision, s.generation, s.extraction_hash,
               s.working_revision_id AS annotation_working_revision, s.created_at::text AS prepared_at,
               {OBJECT_EPOCH_DIGEST_SQL} AS object_basis,
               {REVIEWERS_CONSISTENT} AS valid_access
          FROM workflow.documents d JOIN workflow.annotation_sets s USING (snapshot_id)
          LEFT JOIN workflow.document_inputs di ON d.document_storage_version=1 AND di.snapshot_id=d.snapshot_id
         WHERE """ + ' AND '.join(clauses) + " ORDER BY d.snapshot_id", {**filters, 'actor': actor}).fetchall()
    if any(not row['valid_access'] or row['working_revision_id'] != row['annotation_working_revision'] for row in rows):
        raise QualityViewError(409, 'De bron of toegang is gewijzigd. Vernieuw het overzicht.')
    return rows


def _workflow_members(con, ids):
    if not ids:
        return {}
    statements = con.execute("""
        SELECT h.snapshot_id, h.annotation_id, h.position, v.revision, v.payload_hash
          FROM workflow.annotation_heads h JOIN workflow.annotation_versions v
            USING (snapshot_id,annotation_id,revision)
         WHERE h.snapshot_id=ANY(%s) AND v.status <> 'withdrawn' AND v.payload->>'disposition' IS NULL
           AND v.payload->'ranges' @> '[{"role":"core"}]'::jsonb
         ORDER BY h.snapshot_id,h.position
        """, (ids,)).fetchall()
    # Resolve only objects ever bound to a selected human statement (048); use the latest append
    # position even if a later head retained its identity but changed its annotation binding.
    objects = con.execute("""
        WITH claims AS (SELECT * FROM unnest(%s::text[],%s::text[]) AS claim(sid,aid)),
        candidates AS MATERIALIZED (
            SELECT DISTINCT o.snapshot_id,o.object_id FROM claims
            JOIN workflow.document_objects o ON o.snapshot_id=claims.sid
             AND o.payload#>>'{metadata,human_annotation,annotation_id}'=claims.aid
            WHERE o.payload#>>'{metadata,human_annotation,annotation_id}' IS NOT NULL
        )
        SELECT o.snapshot_id,o.object_id,o.object_version,
               o.payload#>>'{provenance,content_hash}' AS content_hash,
               o.payload#>>'{metadata,human_annotation,annotation_id}' AS annotation_id,
               b.revision AS built_revision, b.payload_hash AS built_hash,
               left(o.payload#>>'{content,clean_text}',140) AS label
          FROM candidates c JOIN LATERAL (SELECT h.* FROM workflow.document_objects h
               WHERE h.snapshot_id=c.snapshot_id AND h.object_id=c.object_id
               ORDER BY h.position DESC LIMIT 1) o ON true
          LEFT JOIN workflow.annotation_versions b
            ON b.snapshot_id=o.snapshot_id AND b.annotation_id=o.payload#>>'{metadata,human_annotation,annotation_id}'
           AND b.revision::text=o.payload#>>'{metadata,human_annotation,revision}'
           AND b.payload_hash=o.payload#>>'{metadata,human_annotation,payload_hash}'
         WHERE o.payload#>'{metadata,human_annotation}' IS NOT NULL
         ORDER BY o.snapshot_id,o.object_id
        """, ([h['snapshot_id'] for h in statements], [h['annotation_id'] for h in statements])).fetchall()
    results = {sid: {'statements': [], 'built': []} for sid in ids}
    current = {}
    for claim in statements:
        sid, aid = claim['snapshot_id'], claim['annotation_id']
        current[sid, aid] = claim
        results[sid]['statements'].append({'snapshot_id': sid, 'annotation_id': aid, 'revision': claim['revision'],
                                           'position': claim['position'] + 1})
    for obj in objects:
        claim = current.get((obj['snapshot_id'], obj['annotation_id']))
        if claim is None:
            continue
        result = results[obj['snapshot_id']]
        if not obj['built_hash'] or not obj['content_hash']:
            result['built'] = None
        elif result['built'] is not None:
            result['built'].append({**obj, 'position': claim['position'] + 1,
                                    'update_pending': obj['built_revision'] != claim['revision']})
    return results


class Workprocess:
    def __init__(self, state):
        self.state = state
        self.store = quality_store(state)
        self._facts = OrderedDict()
        self._publications = OrderedDict()
        self._summaries = OrderedDict()
        self._lock = RLock()

    def _capture(self, actor, filters):
        with workflow_read_transaction(self.state.workflow_document_store) as con:
            cohort = _cohort(con, actor, filters)
            keys = {row['snapshot_id']: (row['snapshot_id'], row['working_revision_id'], row['source_sha256'],
                        row['prepared_at'], row['extraction_hash'], row['generation'], row['object_basis']) for row in cohort}
            with self._lock:
                facts = {sid: self._facts[key] for sid, key in keys.items() if key in self._facts}
                for sid in facts:
                    self._facts.move_to_end(keys[sid])
            missing = _workflow_members(con, [sid for sid in keys if sid not in facts])
        with self._lock:
            for sid, result in missing.items():
                self._facts[keys[sid]] = result
            while len(self._facts) > max(256, len(keys)):
                self._facts.popitem(last=False)
        return cohort, {**facts, **missing}

    def _active(self, cohort, facts):
        selected = {row['snapshot_id']:row for row in cohort if facts[row['snapshot_id']]['built']}
        empty_or_unknown = {sid: ([], '') if local['built'] == [] else (None, None) for sid, local in facts.items()}
        result = dict(empty_or_unknown)
        store = self.state.canonical_publication_store
        if not selected or store is None:
            return result
        try:
            with store._connect() as con:
                con.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                bases = publication.release_bases(con, list(selected))
                for sid, row in selected.items():
                    basis = bases.get(sid)
                    if not basis or not basis['valid']:
                        continue
                    key = (sid, row['working_revision_id'],row['prepared_at'],row['generation'],row['object_basis'],
                           basis['release_basis'],basis['registry_basis'],basis['lineage_basis'])
                    with self._lock:
                        if key in self._publications:
                            result[sid] = self._publications[key]
                            self._publications.move_to_end(key)
                            continue
                    if basis['release_basis'] is None and basis['registry_basis'] is None:
                        # Both canonical sides were observed and are empty for this source.
                        value = []
                    else:
                        value = publication.published_objects(store, con, sid, facts[sid]['built'])
                    # A source's certified member identities are hashed only when that source changes.
                    signature = stable_hash(value) if value else ('' if value == [] else None)
                    result[sid] = (value, signature)
                    with self._lock:
                        self._publications[key] = result[sid]
                # Trim after all hits have been touched. Keep this entire authorized cohort,
                # including cohorts larger than the normal small-cache budget.
                with self._lock:
                    while len(self._publications) > max(256, len(selected)):
                        self._publications.popitem(last=False)
        except Exception:
            return empty_or_unknown
        return result

    def measure(self, actor, filters, *, detail='all', document=None):
        for _ in range(2):
            cohort, facts = self._capture(actor, filters)
            active = self._active(cohort, facts)
            as_of = datetime.now(timezone.utc).isoformat()
            # Workflow and canonical storage can have separate connections/configurations. A stable
            # workflow and permission basis surrounding the registry statement defines their common cut.
            with workflow_read_transaction(self.state.workflow_document_store) as con:
                if cohort == _cohort(con, actor, filters):
                    break
        else:
            raise QualityViewError(409, 'De documenten zijn tijdens het meten gewijzigd. Vernieuw de meting.')

        inputs = {'documents': [{'envelope': {'snapshot_id': row['snapshot_id']}} for row in cohort],
                  'filters': filters, 'basis': stable_hash([cohort, {sid: value[1] for sid,value in active.items()}])}
        key = calculation_key(actor, VERSION, inputs)
        existing = self._read(actor, key, detail, document)
        if existing is not None:
            return self._authorized(existing, actor)
        # Only a new snapshot needs to materialize the three full immutable lists for the store.
        record = self.store.calculate(owner=actor, inputs=inputs, definition=VERSION,
            build=lambda _: self._freeze(cohort, facts, active, filters, as_of))
        if detail != 'all':
            return self.saved(actor, key, detail=detail, document=document)
        return self._authorized(record, actor)

    @staticmethod
    def _freeze(cohort, facts, active, filters, as_of):
        docs = []
        members = {key: [] for key in LABELS}
        unknown_sources = {key: [] for key in LABELS}
        for row in cohort:
            sid = row['snapshot_id']
            group = {**facts[sid], 'published':active[sid][0]}
            counts = {key: len(rows) if rows is not None else None for key, rows in group.items()}
            docs.append({'snapshot_id': sid, 'title': row['title'], 'version': row['version'], 'counts': counts})
            for key, rows in group.items():
                if rows is None:
                    unknown_sources[key].append(sid)
                else:
                    members[key].extend(rows)
        counts = {key: None if unknown_sources[key] else len(rows) for key, rows in members.items()}
        return {'definition_version': VERSION, 'as_of': as_of, 'filters': filters,
                'documents': docs, 'counts': counts, 'members': members, 'unknown_sources': unknown_sources}

    def _read(self, actor, measurement, detail, document):
        if detail == 'all':
            record = self.store.get_measurement(measurement, owner=actor)
            return record if record and record['definition_version'] == VERSION else None
        if detail != 'summary' and detail not in LABELS:
            raise QualityViewError(404, 'Deze selectie is niet beschikbaar.')
        cache_key = (actor, measurement)
        with self._lock:
            cached = self._summaries.get(cache_key) if detail == 'summary' else None
        data = self.store.workprocess_view(measurement, owner=actor, definition=VERSION,
            metric=None if detail == 'summary' else detail, snapshot_id=document, cached_stamp=cached[0] if cached else None)
        if data is None:
            return None
        stamp,report = data
        if cached and cached[0] == stamp:
            report = cached[1]
        if report is None:
            return None
        if detail == 'summary':
            with self._lock:
                self._summaries[cache_key] = (stamp, report)
                self._summaries.move_to_end(cache_key)
                while len(self._summaries) > 32:
                    self._summaries.popitem(last=False)
            report = deepcopy(report)
        return {'calculation_id':measurement, 'report':report}

    def saved(self, actor, measurement, *, detail='all', document=None):
        record = self._read(actor, measurement, detail, document)
        if record is None:
            raise QualityViewError(404, 'Deze meting is niet beschikbaar voor jou.')
        return self._authorized(record, actor)

    def _authorized(self, record, actor):
        report = record['report']
        ids = {d['snapshot_id'] for d in report['documents']}
        if ids != current_quality_scope(self.state, {'account_id': actor}, ids):
            raise QualityViewError(404, 'Deze meting is niet beschikbaar voor jou.')
        return {**report, 'id': record['calculation_id']}
