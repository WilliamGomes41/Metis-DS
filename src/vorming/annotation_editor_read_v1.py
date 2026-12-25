"""Authenticated, bounded reading of the current human annotation workplace."""
from bisect import bisect_right
from contextlib import contextmanager
import hashlib
import json

from src.integrity_kernel import stable_hash
from src.console_error import ConsoleError
from src.vorming import annotation_source_window_v1 as source
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming import annotation_section_coverage_v1 as coverage
from src.vorming import human_annotation_records_v1 as records
from src.vorming.human_annotation_contract_v1 import card_tasks, historical_finding, selection_block_ids, shareable
from src.vorming.human_annotation_preview_v1 import witnessed_selection
from src.vorming.human_annotation_context_proposal_v1 import MAX_BETWEEN
from src.vorming.source_block_reads_v1 import semantic_source_blocks
from src.vorming.source_selection_authorization_v1 import authorize_account
from src.workflows.revision_frontiers_postgres_v1 import OBJECT_EPOCH_DIGEST_SQL
from src.workflows.workflow_transaction_v1 import (
    workflow_read_transaction, workflow_transaction, workflow_transaction_active,
)

WITNESS = 'annotation-frontier-v1:'


def _document(con, actor, snapshot_id):
    row = con.execute("""
        SELECT d.snapshot_id,d.class,d.title,d.source_sha256 AS sha256,d.source_version AS version,
               d.source_id,d.document_id,d.content_kind,d.uploader_account_id,d.working_revision_id,
               jsonb_build_object('review_policy',policy.value->'review_policy',
                                  'review_configuration',policy.value->'review_configuration') AS envelope,
               policy.value->'named_reviewers' AS named,
               ARRAY(SELECT account_id FROM workflow.document_reviewers WHERE snapshot_id=d.snapshot_id
                     ORDER BY account_id) AS assigned,
               s.source_identity,s.extraction_hash,s.normalization,s.generation,s.current_seal_id,
               s.working_revision_id AS annotation_revision,
               seal.generation AS sealed_generation,d.formation_evidence_id
        FROM workflow.documents d LEFT JOIN workflow.annotation_sets s USING(snapshot_id)
        LEFT JOIN workflow.annotation_seals seal ON seal.seal_id=s.current_seal_id
        CROSS JOIN LATERAL (SELECT COALESCE(d.review_read_envelope, CASE WHEN d.document_storage_version=1
                            THEN workflow.current_document_envelope(d) ELSE d.envelope_payload END) AS value) policy
        WHERE d.snapshot_id=%s
        """, (snapshot_id,)).fetchone()
    if row is None:
        raise ConsoleError('unknown_snapshot')
    envelope = dict(row.pop('envelope') or {})
    named = row.pop('named')
    assigned = row.pop('assigned')
    if not isinstance(named,list) or sorted(named) != assigned:
        raise ConsoleError('workflow_document_unavailable')
    envelope.update({key:row[key] for key in ('snapshot_id','class','title','sha256','version','source_id','document_id',
                                              'content_kind','uploader_account_id','working_revision_id')})
    envelope['named_reviewers'] = assigned
    authorize_account(actor, envelope)
    fields = ('snapshot_id','source_id','document_id','version','content_kind','sha256')
    if row['source_identity'] is not None and (row['source_identity'] != {k: row[k] for k in fields} or
            row['annotation_revision'] != row['working_revision_id']):
        raise ConsoleError('annotation_representation_stale')
    row['envelope'] = envelope
    return row


def locked_source(console, con, actor_id, snapshot_id):
    """Read the current editor source within the caller's authorized write transaction."""
    return _document(con, console._account(actor_id, current=True), snapshot_id)


def landing(console, *, actor_id, snapshot_id, open_editor=False, annotation_id=None, block=None):
    with capture_source(console, actor_id, snapshot_id, indexed=open_editor, landing=True) as (con, row, nav, header):
        result = {'ready':row['source_identity'] is not None, 'envelope':row['envelope']}
        if nav is not None:
            result['editor'] = _overview(console, con, row, nav, header, annotation_id, block, None, None)
        return result


@contextmanager
def capture_source(console, actor_id, snapshot_id, *, indexed=True, landing=False):
    store = console.workflow_document_store
    for attempt in range(2):
        actor = console._account(actor_id,current=True)
        with workflow_read_transaction(store) as con:
            row = _document(con, actor, snapshot_id)
            if landing and (not indexed or row['source_identity'] is None or row['class'] == 'beslisboom'):
                yield con, row, None, None
                return
            if row['source_identity'] is None:
                raise ConsoleError('annotation_source_not_prepared')
            if not indexed:
                yield con, row, None, None
                return
            if row['class'] == 'beslisboom':
                raise ConsoleError('annotation_source_window_unavailable')
            index = source.navigation(con, row)
            if index is not None:
                yield con, row, *index
                return
        if not attempt:
            source.upgrade_legacy(store, row)
    raise ConsoleError('annotation_representation_stale')


def object_witness(con, snapshot_id):
    row = con.execute(f'SELECT {OBJECT_EPOCH_DIGEST_SQL} AS revision FROM (VALUES (%s::text)) d(snapshot_id)',
                      (snapshot_id,)).fetchone()
    return WITNESS + row['revision']


def captured_basis(console, con, row, expected=None):
    sid = row['snapshot_id']
    legacy = isinstance(expected,str) and not expected.startswith(WITNESS)
    token = console.workflow_document_store.objects_revision(sid) if legacy else object_witness(con,sid)
    return {**{k:row[k] for k in ('snapshot_id','working_revision_id','extraction_hash','normalization','generation')},
            'objects_revision':token}


def basis(console, *,actor_id,snapshot_id,annotation_id=None,expected_objects_revision=None, required_class=None,
          expected_question=None):
    with capture_source(console,actor_id,snapshot_id,indexed=False) as (con,row,_,__):
        if required_class and row["class"] != required_class:
            raise ConsoleError("annotation_selection_invalid")
        result = captured_basis(console,con,row,expected_objects_revision)
        if annotation_id:
            head = con.execute('SELECT revision FROM workflow.annotation_heads WHERE snapshot_id=%s AND annotation_id=%s',
                               (snapshot_id,annotation_id)).fetchone()
            result['revision'] = head['revision'] if head else 0
            if head and expected_question and _entry(con, snapshot_id, annotation_id)['object_type'] != expected_question:
                raise ConsoleError('annotation_suggestion_stale')
        return result


def current_receipt(console, *, actor_id, snapshot_id, annotation_id, command_id):
    """Only acknowledge this actor's exact command while its card is still current."""
    with capture_source(console, actor_id, snapshot_id, indexed=False) as (con, row, _, __):
        if row['class'] != 'richtlijn':
            return None
        history = console.workflow_document_store.annotation_sharing
        result = history.actor_receipt(con, snapshot_id, actor_id, command_id)
        if (result and result.get('annotation_id') == annotation_id and result['generation'] == row['generation']
                and _entry(con, snapshot_id, annotation_id)['revision'] == result['revision']):
            return result
        return None


def _check_source(row, extraction_hash, normalization):
    if (extraction_hash is not None and extraction_hash != row['extraction_hash'] or
            normalization is not None and normalization != row['normalization']):
        raise ConsoleError('annotation_representation_stale')


def _marks(con, sid, block_ids):
    if not block_ids:
        return []
    return con.execute("""
        SELECT h.annotation_id, a->>'block_id' AS block_id,a->>'role' AS role,
               (a->>'start')::int AS start,(a->>'end')::int AS end
        FROM workflow.annotation_heads h JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision)
        CROSS JOIN LATERAL jsonb_array_elements(v.payload->'ranges') a
        WHERE h.snapshot_id=%s AND v.status<>'withdrawn'
          AND jsonb_path_query_array(v.payload,'$.ranges[*].block_id') ?| %s
          AND a->>'block_id'=ANY(%s) ORDER BY h.position
    """,(sid,block_ids,block_ids)).fetchall()


def _read_page(console, con, row, nav, header, block, position, expected, *, before=None):
    view = source.page(con,nav,header,block=block,position=position,before=before)
    return {**captured_basis(console,con,row,expected),**view,
            'marks':_marks(con,row['snapshot_id'],[b['block_id'] for b in view['blocks']])}


def window(console, *,actor_id,snapshot_id,block=None,position=None,before=None,extraction_hash=None,normalization=None,
           expected_objects_revision=None):
    with capture_source(console,actor_id,snapshot_id) as (con,row,nav,header):
        _check_source(row,extraction_hash,normalization)
        return _read_page(console,con,row,nav,header,block,position,expected_objects_revision,before=before)


def _entry(con, sid, annotation, *, stored=False):
    if not annotation:
        return None
    r = con.execute('SELECT v.annotation_id,v.revision,v.author_id,v.payload,v.payload_hash '
                    'FROM workflow.annotation_heads h JOIN workflow.annotation_versions v '
                    'USING(snapshot_id,annotation_id,revision) WHERE h.snapshot_id=%s AND h.annotation_id=%s',
                    (sid,annotation)).fetchone()
    if not r:
        raise ConsoleError('annotation_not_found')
    if stable_hash(r['payload']) != r['payload_hash']:
        raise ConsoleError('annotation_integrity_failed')
    if stored:
        return r
    return {'annotation_id':r['annotation_id'], 'revision':r['revision'], 'author_id':r['author_id'], **r['payload']}


def literal_quote(anchor, blocks):
    block = blocks.get(anchor['block_id'])
    if block is None:
        raise ConsoleError('annotation_representation_stale')
    text = block['text'][anchor['start']:anchor['end']]
    if hashlib.sha256(text.encode()).hexdigest() != anchor['quote_sha256']:
        raise ConsoleError('annotation_integrity_failed')
    return text


def _pending_bindings(con, snapshot_id, object_ids):
    """Follow 037's current evidence edges starting at the requested cards."""
    rows = con.execute("""
        WITH RECURSIVE reachable(root, object_id) AS (
          SELECT id, id FROM unnest(%(ids)s::text[]) AS requested(id)
          UNION
          SELECT r.root, target.id FROM reachable r
          CROSS JOIN LATERAL (
            SELECT payload, review_dependency_keys->'objects' AS object_keys
              FROM workflow.document_objects
             WHERE snapshot_id=%(sid)s AND object_id=r.object_id ORDER BY position DESC LIMIT 1
          ) head
          CROSS JOIN LATERAL jsonb_array_elements(head.object_keys) dependency(value)
          CROSS JOIN LATERAL (SELECT dependency.value #>> '{}' AS id) target
          WHERE jsonb_typeof(dependency.value)='string' AND (
            EXISTS (SELECT 1 FROM unnest(ARRAY[head.payload->'proposed_knowledge_relations',
                       head.payload->'confirmed_knowledge_relations',head.payload->'relations',
                       head.payload->'confirmed_relations']) family(links)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE WHEN jsonb_typeof(links)='array' THEN links ELSE '[]'::jsonb END) edge
                    WHERE edge->>'target_object_id'=target.id
                      AND edge->>'relation_type' NOT IN ('parent','child','child_of'))
            OR head.payload @> jsonb_build_object('metadata',jsonb_build_object('confirmed_source_context',
                 jsonb_build_array(jsonb_build_object('source_object_id',target.id)))))
        )
        SELECT DISTINCT r.root FROM reachable r
        CROSS JOIN LATERAL (
          SELECT payload#>>'{metadata,human_annotation,annotation_id}' AS annotation_id,
                 payload#>>'{metadata,human_annotation,revision}' AS revision
            FROM workflow.document_objects
           WHERE snapshot_id=%(sid)s AND object_id=r.object_id ORDER BY position DESC LIMIT 1
        ) head
        JOIN workflow.annotation_heads h ON h.snapshot_id=%(sid)s AND h.annotation_id=head.annotation_id
        WHERE h.revision::text IS DISTINCT FROM head.revision
        """, {'sid': snapshot_id, 'ids': object_ids}).fetchall()
    return {row['root'] for row in rows}


def _bindings(con,row,ids):
    if not ids or not row['formation_evidence_id']:
        return {}
    # Use the persisted annotation identity lookup and verify the actual current
    # row. A previously built object can have additional review revisions.
    bindings = con.execute("""
        SELECT DISTINCT ON (o.payload#>>'{metadata,human_annotation,annotation_id}')
               o.payload#>>'{metadata,human_annotation,annotation_id}' AS annotation_id,
               o.object_id,o.object_version,o.payload#>>'{content,clean_text}' AS text,
               jsonb_array_length(o.review_dependency_keys->'objects') > 0 AS has_dependencies,
               h.revision::text IS DISTINCT FROM o.payload#>>'{metadata,human_annotation,revision}' AS pending
        FROM workflow.document_objects o JOIN workflow.annotation_heads h
          ON h.snapshot_id=o.snapshot_id AND h.annotation_id=o.payload#>>'{metadata,human_annotation,annotation_id}'
        WHERE o.snapshot_id=%s AND o.payload#>>'{metadata,human_annotation,annotation_id}'=ANY(%s)
          AND NOT EXISTS (SELECT 1 FROM workflow.document_objects later
                          WHERE later.snapshot_id=o.snapshot_id AND later.object_id=o.object_id AND later.position>o.position)
        ORDER BY o.payload#>>'{metadata,human_annotation,annotation_id}',o.position DESC
        """,(row['snapshot_id'],ids)).fetchall()
    # A mismatching own head is already pending. A matching isolated object
    # cannot inherit pending status, so it never needs a source-wide traversal.
    indirect = [b['object_id'] for b in bindings if b.pop('has_dependencies') and not b['pending']]
    if indirect and row['generation'] != row['sealed_generation']:
        inherited = _pending_bindings(con, row['snapshot_id'], indirect)
        for binding in bindings:
            binding['pending'] = binding['pending'] or binding['object_id'] in inherited
    return {r.pop('annotation_id'):r for r in bindings}


COVERAGE_PAGE = 12


def _section_cores(con, row, nav, header, start, end, *, extra=()):
    # Range identities are enough for the authoritative section fingerprint.
    # The block interval and the saved-range index exclude other sections.
    starts, ends = zip((start, end), *extra)
    return con.execute("""
        WITH intervals AS (SELECT * FROM unnest(%s::integer[], %s::integer[]) r(start, finish)),
        section_blocks AS MATERIALIZED (
            SELECT ordinal, block_id FROM workflow.source_read_blocks
            JOIN intervals ON ordinal >= start AND ordinal < finish
            WHERE views_id=%s AND view_name=%s
        )
        SELECT h.annotation_id, b.ordinal, b.block_id,
               (a->>'start')::int AS start, (a->>'end')::int AS stop
        FROM workflow.annotation_heads h JOIN workflow.annotation_versions v USING (snapshot_id,annotation_id,revision)
        CROSS JOIN LATERAL jsonb_array_elements(v.payload->'ranges') a
        JOIN section_blocks b ON b.block_id=a->>'block_id'
        WHERE h.snapshot_id=%s AND v.status='ready' AND a->>'role'='core'
          AND NOT (v.payload ? 'disposition')
          AND jsonb_path_query_array(v.payload,'$.ranges[*].block_id') ?| ARRAY(SELECT block_id FROM section_blocks)
        """, (list(starts), list(ends), nav['root'], header['aliases']['full'], row['snapshot_id'])).fetchall()


def coverage_view(console, *, actor_id, snapshot_id, offset=0, extraction_hash=None, normalization=None):
    from src.vorming.annotation_document_check_v1 import read as read_round

    if type(offset) is not int or offset < 0:
        raise ConsoleError('annotation_source_position_invalid')
    with capture_source(console, actor_id, snapshot_id) as (con, row, nav, header):
        _check_source(row, extraction_hash, normalization)
        current_round = read_round(con, snapshot_id)
        definition = structure.read(con, snapshot_id)
        if definition is None or (current_round or {}).get('phase') != 'checking':
            raise ConsoleError('annotation_coverage_scope_closed')
        outline = list(definition['entries'])
        starts = list(nav['section_starts'])
        if [h['block_id'] for h in outline] != [h['block_id'] for h in nav['headings']]:
            raise ConsoleError('annotation_representation_stale')
        if nav['first'] and (not starts or starts[0] != 0):
            title = 'Vóór de eerste kop' if outline else 'Hele document'
            outline.insert(0, {'block_id': nav['first'], 'title': title, 'level': 1})
            starts.insert(0, 0)
        if offset >= max(1, len(outline)):
            raise ConsoleError('annotation_source_position_invalid')
        end = min(offset + COVERAGE_PAGE, len(outline))
        page = outline[offset:end]
        ids = [entry['block_id'] for entry in page]
        headings = definition['entries'] or outline
        top_level = min((entry['level'] for entry in headings), default=1)
        chapters = {entry['block_id'] for entry in headings if entry['level'] == top_level}
        recorded = con.execute("""
            SELECT scope, (SELECT jsonb_object_agg(id, confirmations->id)
                FROM unnest(%s::text[]) k(id) WHERE confirmations ? id) AS receipts
            FROM workflow.annotation_section_coverage WHERE snapshot_id=%s
            """, (sorted(chapters.union(ids)), snapshot_id)).fetchone() or {'scope': 'selection', 'receipts': {}}
        result = {'scope': recorded['scope'], 'basis': stable_hash(definition), 'sections': []}
        if result['scope'] == 'full' and page:
            receipts = recorded['receipts'] or {}
            # Unconfirmed chapters are open. Check only the additional ranges
            # that distinguish an existing checked receipt from a stale one.
            confirmed_chapters = chapters.intersection(receipts)
            additional = [(index, section) for index, section in enumerate(outline)
                          if section['block_id'] in confirmed_chapters and not offset <= index < end]
            ends = [*starts[1:], nav['total']]
            intervals = [(starts[index], ends[index]) for index, _ in additional]
            groups = {key: [] for key in (*ids, *(section['block_id'] for _, section in additional))}
            for anchor in _section_cores(con, row, nav, header, starts[offset], ends[end - 1], extra=intervals):
                key = outline[bisect_right(starts, anchor['ordinal']) - 1]['block_id']
                groups[key].append((anchor['annotation_id'], anchor['block_id'], anchor['start'], anchor['stop']))
            statuses = {chapter: 'open' for chapter in chapters}
            for item in [*page, *(section for _, section in additional)]:
                key = item['block_id']
                progress = coverage.section_progress(result['basis'], item, groups[key], receipts.get(key))
                if key in chapters:
                    statuses[key] = progress['status']
                if key in ids:
                    result['sections'].append(progress)
            result['chapter_statuses'] = statuses
            result['page'] = {'start': offset, 'end': end, 'total': len(outline), 'size': COVERAGE_PAGE}
        return {**{key:row[key] for key in ('working_revision_id','generation','extraction_hash','normalization')},
                'document_round':current_round, 'current_build':records.latest_build(con, snapshot_id),
                'build_is_current':bool(row['current_seal_id'] and row['sealed_generation']==row['generation']),
                structure.KEY:definition, coverage.KEY:result, 'coverage_outline':outline,
                'contents_positions': {entry['block_id']: start for entry, start in zip(outline, starts)},
                'blocks':[{'block_id':nav['first']}] if nav['first'] else []}


def overview(console, *,actor_id,snapshot_id,annotation_id=None,block=None,position=None,expected_objects_revision=None):
    with capture_source(console,actor_id,snapshot_id) as (con,row,nav,header):
        return _overview(console, con, row, nav, header, annotation_id, block, position, expected_objects_revision)


def _overview(console, con, row, nav, header, annotation_id, block, position, expected_objects_revision):
    from src.vorming.annotation_document_check_v1 import read as read_round
    from src.vorming.human_annotation_contract_v1 import historical_finding
    snapshot_id = row['snapshot_id']
    entry = _entry(con,snapshot_id,annotation_id)
    anchors = []
    if entry:
        anchors = list(entry['ranges']) + list(entry.get('declined_context',[]))
        anchors.extend(a for a in (entry.get('pending_range'),entry.get('recommendation_strength_label')) if a)
        if block is None and position is None and anchors:
            primary = next((a for a in anchors if a.get('role')=='core'),anchors[0])
            block = primary['block_id']
    state = _read_page(console,con,row,nav,header,block,position,expected_objects_revision)
    by_id = {b['block_id']:b for b in state['blocks']}
    linked = selection_block_ids(entry)
    if entry and entry.get('required_links'):
        from src.vorming.human_annotation_contract_v1 import _validate_historical_links, _validate_relationship_id
        for relationship in entry['required_links']:
            key = relationship['relationship_id']
            _validate_relationship_id(key,relationship['role'],annotation_id)
            linked.add(json.loads(key.removeprefix('link-v1:'))[2])
    extra = source.read_blocks(con,nav,header,block_ids=linked-by_id.keys())
    by_id.update({b['block_id']:b for b in extra})
    if entry and entry.get('required_links'):
        _validate_historical_links(entry,annotation_id,by_id)
    for a in anchors:
        a['quote'] = literal_quote(a,by_id)
    if entry and (finding := historical_finding(entry)):
        entry['historical_finding'] = finding
    definition = structure.read(con,snapshot_id)
    current_round = read_round(con,snapshot_id)
    active = records.latest_build(con,snapshot_id)
    state.update(source_identity=row['source_identity'], document_class=row['class'],
                 title=row['title'], entries=[entry] if entry else [],
                 anchor_blocks=extra,object_bindings=_bindings(con,row,[annotation_id] if entry else []),
                 document_round=current_round,current_build=active,
                 build_is_current=bool(row['current_seal_id'] and row['sealed_generation']==row['generation']))
    if definition is not None:
        state[structure.KEY]=definition
    return state


def _selection_findings(console, con, row, nav, header, cards_by_id, positions, basis, inspect_card):
    """Read evidence once per page and merge overlapping windows before checking each card."""

    if not cards_by_id:
        return {}
    fragments = source.exact_fragments(console.workflow_document_store, con, row, nav, header, positions)
    blocks = semantic_source_blocks(fragments)
    windows = {}
    for key, card in cards_by_id.items():
        core = next((a for a in card['payload']['ranges'] if a['role'] == 'core'), None)
        if core:
            pos = positions[core['block_id']]
            windows[key] = (max(0, pos - MAX_BETWEEN - 1), pos + 1)
    intervals = []
    for start, end in sorted(set(windows.values())):
        if intervals and start <= intervals[-1][1]:
            intervals[-1] = (intervals[-1][0], max(end, intervals[-1][1]))
        else:
            intervals.append((start, end))
    context = {}
    for start, end in intervals:
        rows = source.read_blocks(con, nav, header, start=start, end=end)
        context.update(enumerate(rows, start))
    findings = {}
    for key, card in cards_by_id.items():
        if historical_finding(card['payload']):
            findings[key] = True
            continue
        previous = [context[i] for i in range(*windows.get(key, (0, 0)))]
        result = inspect_card(card, fragments, previous, row['class'], basis, blocks=blocks)
        findings[key] = bool(result['codes'])
    return findings


def cards(console, *, actor_id, snapshot_id, offset=0, limit=40, sharing=False, selection=False,
          expected_objects_revision=None, inspect_card=None):
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:
        raise ConsoleError('annotation_source_position_invalid')
    with capture_source(console,actor_id,snapshot_id) as (con,row,nav,header):
        rows=con.execute("""
            WITH saved AS MATERIALIZED (
              SELECT h.annotation_id,h.position,h.revision,v.status,
                  (extract(epoch from v.recorded_at)*1000000)::bigint AS modified_us,
                  COALESCE((SELECT jsonb_agg(a ORDER BY ord) FROM jsonb_array_elements(v.payload->'ranges')
                            WITH ORDINALITY AS ranges(a,ord) WHERE a->>'role'='core'),
                           CASE WHEN jsonb_typeof(v.payload->'pending_range')='object' THEN
                                jsonb_build_array(v.payload->'pending_range') END) AS cores
              FROM workflow.annotation_heads h JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision)
              WHERE h.snapshot_id=%s AND v.status<>'withdrawn' AND NOT (v.payload ? 'disposition')
            ), visible AS (SELECT * FROM saved WHERE cores IS NOT NULL)
            SELECT (SELECT count(*) FROM visible) AS total,COALESCE((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.position)
               FROM (SELECT * FROM visible ORDER BY position OFFSET %s LIMIT %s) p),'[]'::jsonb) AS page
            """,(snapshot_id,offset,limit)).fetchone()
        entries=rows['page']
        ids={a['block_id'] for e in entries for a in e['cores']}
        extra = {}
        if sharing or selection:
            if row['class'] != 'richtlijn':
                raise ConsoleError('annotation_selection_invalid')
            extra['basis'] = captured_basis(console, con, row, expected_objects_revision)
            cards_by_id = console.workflow_document_store.annotation_sharing.heads(
                con, snapshot_id, [e['annotation_id'] for e in entries])
            for e in entries:
                payload = cards_by_id[e['annotation_id']]['payload']
                if selection:
                    ids.update(selection_block_ids(payload))
                    continue
                tasks = card_tasks(payload.get('object_type')) if (not historical_finding(payload)
                    and any(a['role'] == 'core' for a in payload['ranges'])) else {}
                e['object_type'] = payload.get('object_type')
                e['eligible_roles'] = sorted({t['role'] for t in tasks.values()})
                e['eligible_tasks'] = list(tasks)
                e['shareable'] = [dict(anchor, index=index, source_type=e['object_type'])
                                  for index, anchor in enumerate(payload['ranges'])
                                  if shareable(payload, anchor)]
                ids.update(a['block_id'] for a in e['shareable'])
        blocks={b['block_id']:b for b in source.read_blocks(con,nav,header,block_ids=ids)}
        if selection:
            positions = source.ordinals(con, nav, header, ids)
            # Only the editor requests findings. Other readers need the selection alone.
            if inspect_card is not None:
                findings = _selection_findings(console, con, row, nav, header, cards_by_id, positions,
                                               extra['basis'], inspect_card)
        for e in entries:
            if selection:
                first = min(e['cores'], key=lambda a: (positions[a['block_id']], a['start']))
                e['source_order'] = [positions[first['block_id']], first['start']]
                payload = cards_by_id[e['annotation_id']]['payload']
                anchors = [*payload['ranges'], *payload.get('declined_context', [])]
                for anchor in [*anchors, payload.get('pending_range'), payload.get('recommendation_strength_label')]:
                    if anchor:
                        literal_quote(anchor, blocks)
                e['selection'] = witnessed_selection(payload, blocks)
                e['historical'] = historical_finding(payload)
                if inspect_card is not None:
                    e['has_findings'] = findings[e['annotation_id']]
                e['places'] = {key: positions[key] + 1 for key in selection_block_ids(payload)}
            for anchor in e.get('shareable', []):
                anchor['quote'] = literal_quote(anchor, blocks)
                del anchor['quote_sha256']
            cores=e.pop('cores')
            if selection:
                continue
            e.pop('modified_us')
            text=' '.join(literal_quote(a,blocks) for a in cores)
            e.update(block_id=cores[0]['block_id'],excerpt=text[:100]+('…' if len(text)>100 else ''))
        return {**extra, 'entries':entries,'object_bindings':_bindings(con,row,[e['annotation_id'] for e in entries]),
                'total':rows['total'],'offset':offset,'generation':row['generation']}


def search(console, *,actor_id,snapshot_id,query,after=-1,limit=20,extraction_hash=None,normalization=None):
    if not isinstance(query,str) or not query.strip() or len(query)>200 or after < -1 or not 1<=limit<=100:
        raise ConsoleError('annotation_source_search_invalid')
    with capture_source(console,actor_id,snapshot_id) as (con,row,nav,header):
        _check_source(row,extraction_hash,normalization)
        matches=con.execute("""
            SELECT ordinal,block_id FROM workflow.source_read_blocks WHERE views_id=%s AND view_name=%s
              AND ordinal>%s AND strpos(lower(payload#>>'{0,text}'),lower(%s))>0 ORDER BY ordinal LIMIT %s
            """,(nav['root'],header['aliases']['full'],after,query,limit+1)).fetchall()
        found=matches[:limit]
        blocks=source.read_blocks(con,nav,header,block_ids=[r['block_id'] for r in found])
        results=[]
        for r,b in zip(found,blocks):
            start=max(0,b['text'].lower().find(query.lower())-35)
            results.append({'block_id':r['block_id'],'position':r['ordinal'],'excerpt':b['text'][start:start+145]})
        return {'matches':results,'next':found[-1]['ordinal'] if len(matches)>limit else None,
                'extraction_hash':row['extraction_hash']}


def source_for_anchors(console, *,actor_id,snapshot_id,extraction_hash,normalization,block_ids,core_block=None):
    # A correction can already own the native command serializing publication.
    # Ordinary saves take a read-only snapshot before acquiring the write lock.
    in_command = workflow_transaction_active()
    transaction = workflow_transaction if in_command else workflow_read_transaction
    store = console.workflow_document_store
    for attempt in range(2):
        actor = console._account(actor_id, current=True)
        with transaction(store) as con:
            row = _document(con, actor, snapshot_id)
            if row['source_identity'] is None:
                raise ConsoleError('annotation_source_not_prepared')
            if row['class'] == 'beslisboom':
                return None
            _check_source(row, extraction_hash, normalization)
            if not block_ids:
                return {'row': row, 'blocks': [], 'proposal_blocks': [], 'fragments': []}
            index = source.navigation(con, row)
            if index is not None:
                return _source_for_anchors(console, con, row, *index, block_ids, core_block,
                                           missing_block_error='annotation_anchor_invalid')
            if in_command:
                # A pre-index pin still has its verified original extraction. The
                # enclosing command must not start independent index maintenance.
                return None
        if attempt == 0:
            source.upgrade_legacy(store, row)
    raise ConsoleError('annotation_representation_stale')


def _source_for_anchors(console, con, row, nav, header, block_ids, core_block, *,
                        missing_block_error='annotation_representation_stale'):
    ids = set(block_ids)
    blocks = source.read_blocks(con, nav, header, block_ids=ids, missing_block_error=missing_block_error) if ids else []
    previous = []
    if isinstance(core_block, str) and core_block:
        position = source.ordinals(con, nav, header, [core_block]).get(core_block)
        if position is None:
            raise ConsoleError('annotation_representation_stale')
        previous = source.read_blocks(con, nav, header, start=max(0, position - MAX_BETWEEN - 1), end=position + 1)
    fragments = source.exact_fragments(console.workflow_document_store, con, row, nav, header, ids) if ids else []
    return {'row': row, 'blocks': blocks, 'proposal_blocks': previous, 'fragments': fragments}


def check_input(console, *, actor_id, snapshot_id, annotation_id):
    """Capture one protected card, its original anchors and the edit precondition together."""
    from src.vorming.human_annotation_contract_v1 import historical_finding
    for require_index in (False, True):
        with capture_source(console, actor_id, snapshot_id, indexed=require_index) as (con, row, nav, header):
            if row['class'] == 'beslisboom':
                raise ConsoleError('annotation_source_window_unavailable')
            entry = _entry(con, snapshot_id, annotation_id, stored=True)
            entry['document_class'] = row['class']
            payload = entry['payload']
            basis = captured_basis(console, con, row)
            if historical_finding(payload):
                # A historical relationship may refer to a removed range.
                return entry, records.read_set(console, snapshot_id)[1], [], basis
            ids = selection_block_ids(payload)
            if not ids:
                return entry, [], [], basis
            if nav is None:
                index = source.navigation(con, row)
                if index is None:
                    # Only a legacy card with actual anchors needs an index upgrade.
                    continue
                nav, header = index
            core = next((a for a in payload['ranges'] if a['role'] == 'core'), payload.get('pending_range'))
            data = _source_for_anchors(console, con, row, nav, header, ids,
                                       core['block_id'] if core and core['role'] == 'core' else None)
            return entry, data['fragments'], data['proposal_blocks'], basis
