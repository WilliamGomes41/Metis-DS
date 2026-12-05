"""Indexed navigation of the exact source pinned by a human annotation set.

Migration 026 owns immutable, individually hashed canonical blocks. The small
navigation record contains only headings, page anchors and the matching root.
"""
from src.integrity_kernel import stable_hash
from src.operations_console_v1 import ConsoleError
from src.vorming import confirmed_document_structure_v1 as structure
from src.vorming.prepared_source_views_v1 import contract
from src.vorming.source_preparation_context_v1 import KEY
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from src.workflows.formation_task_store_v1 import FormationTaskStore
from src.workflows.review_source_records_v1 import block_fragments
from src.workflows.workflow_documents_postgres_v1 import _json_text

VERSION = 'annotation-source-navigation-v1'
SIZE = 24


def fail(code='annotation_representation_stale'):
    raise ConsoleError(code)


def navigation_id(extraction):
    return stable_hash({'extraction_hash': extraction, 'source_contract': contract(), 'navigation': VERSION})


def prepare_index(store, record):
    """CPU work and canonical oracle comparison occur before the command lock."""
    source = record['source']
    indexed, raw = FormationTaskStore(store).prepare_annotation_source(record)
    blocks = semantic_source_blocks(raw)
    headings = structure.proposed(blocks)
    heading_ids = {row['block_id'] for row in headings}
    starts = [i for i, block in enumerate(blocks) if block['block_id'] in heading_ids]
    pages = {}
    locations = {row['fragment_id']: row.get('source_page') for row in raw}
    for block in blocks:
        for fid in block['source_fragment_ids']:
            if page := locations.get(fid):
                pages.setdefault(page, block['block_id'])
    navigation = {'version': VERSION, 'source': source, 'extraction_hash': record['record_hash'],
                  'normalization': 'metis-visible-prose-codepoints-v1', 'root': indexed.views_id,
                  'root_hash': indexed.header_hash, 'total': len(blocks),
                  'first': blocks[0]['block_id'] if blocks else None, 'headings': headings, 'section_starts': starts,
                  'pages': [{'page': page, 'block_id': anchor} for page, anchor in pages.items()]}
    return indexed, navigation


def retain(con, store, prepared):
    indexed, navigation = prepared
    FormationTaskStore(store).publish_review_source(indexed, con=con)
    nav_id = navigation_id(indexed.extraction_hash)
    digest = stable_hash(navigation)
    con.execute('INSERT INTO workflow.formation_source_views(views_id,extraction_hash,payload_hash,payload) '
                'VALUES(%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING',
                (nav_id, indexed.extraction_hash, digest, _json_text(navigation)))
    present = con.execute('SELECT extraction_hash,payload_hash,payload=%s::jsonb AS same '
                          'FROM workflow.formation_source_views WHERE views_id=%s',
                          (_json_text(navigation),nav_id)).fetchone()
    if (not present or not present['same'] or present['extraction_hash'] != indexed.extraction_hash
            or present['payload_hash'] != digest):
        fail('annotation_integrity_failed')


def navigation(con, row):
    sid = row['snapshot_id']
    extraction = row['extraction_hash']
    views_id = stable_hash({'extraction_hash': extraction, 'contract': contract()})
    record = con.execute('SELECT n.payload,n.payload_hash,n.extraction_hash,r.header,r.header_hash,r.sealed,'
                         'r.extraction_hash AS root_extraction FROM workflow.formation_source_views n '
                         'LEFT JOIN workflow.source_read_roots r ON r.views_id=%s WHERE n.views_id=%s',
                         (views_id, navigation_id(extraction))).fetchone()
    if record is None:
        return None
    nav, header = record['payload'], record['header']
    if (not record['sealed'] or stable_hash(header) != record['header_hash'] or
            stable_hash(nav) != record['payload_hash'] or nav['root_hash'] != record['header_hash'] or
            record['extraction_hash'] != extraction or record['root_extraction'] != extraction or
            nav.get('version') != VERSION or nav.get('normalization') != row['normalization'] or
            nav.get('extraction_hash') != extraction or nav.get('root') != views_id or
            nav.get('source') != row['source_identity'] or header.get('source') != row['source_identity'] or
            header.get('views_id') != views_id or header.get('contract') != contract() or
            header.get('extraction_hash') != extraction or header.get('source',{}).get('snapshot_id') != sid):
        fail('annotation_integrity_failed')
    return nav, header


def upgrade_legacy(store, row):
    """One indexed projection of previously pinned bytes. Concurrent callers share the immutable winner."""
    # A session lock serialises maintenance of this one extraction across processes.
    # Autocommit leaves no database transaction open while normalizing the source.
    with store._connect() as con:
        con.autocommit = True
        key = int(navigation_id(row['extraction_hash'])[:15], 16)
        con.execute('SELECT pg_advisory_lock(%s)', (key,))
        try:
            if navigation(con, row) is not None:
                return False
            record = con.execute('SELECT payload FROM workflow.prepared_extraction_versions '
                                 'WHERE record_hash=%s AND snapshot_id=%s',
                                 (row['extraction_hash'], row['snapshot_id'])).fetchone()
            if (not record or record['payload'].get('source') != row['source_identity'] or
                    record['payload'].get('record_hash') != row['extraction_hash']):
                fail()
            prepared = prepare_index(store, record['payload'])
            with con.transaction():
                retain(con, store, prepared)
            return True
        finally:
            con.execute('SELECT pg_advisory_unlock(%s)', (key,))


def prepare_existing_windows(store, *, apply=False, snapshot_id=None):
    """Prepare already pinned sources outside the user's first request.

    Check mode only reads identities and navigation headers. Each missing
    projection commits independently, so an interrupted run can resume.
    """
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction

    after = ''
    checked = indexed = remaining = 0
    while True:
        with workflow_read_transaction(store) as con:
            rows = con.execute("""
                SELECT s.snapshot_id,s.extraction_hash,s.normalization,s.source_identity,
                       s.working_revision_id=d.working_revision_id AND s.source_identity=jsonb_build_object(
                           'snapshot_id',d.snapshot_id,'source_id',d.source_id,'document_id',d.document_id,
                           'version',d.source_version,'content_kind',d.content_kind,'sha256',d.source_sha256) AS valid
                  FROM workflow.annotation_sets s JOIN workflow.documents d USING(snapshot_id)
                 WHERE d.class <> 'beslisboom' AND s.snapshot_id>%s
                   AND (%s::text IS NULL OR s.snapshot_id=%s)
                 ORDER BY s.snapshot_id LIMIT 32
                """, (after, snapshot_id, snapshot_id)).fetchall()
            if not rows:
                break
            if any(not row['valid'] for row in rows):
                fail()
            missing = [row for row in rows if navigation(con, row) is None]
        checked += len(rows)
        if apply:
            for row in missing:
                indexed += int(upgrade_legacy(store, row))
        else:
            remaining += len(missing)
        after = rows[-1]['snapshot_id']
    if snapshot_id is not None and not checked:
        fail('annotation_source_not_prepared')
    return {'checked': checked, 'indexed': indexed, 'remaining': remaining,
            'status': 'pending' if remaining else 'ready'}


def ordinals(con, nav, header, block_ids):
    if not block_ids:
        return {}
    rows = con.execute('SELECT block_id,ordinal FROM workflow.source_read_blocks WHERE views_id=%s '
                       'AND view_name=%s AND block_id=ANY(%s)',
                       (nav['root'], header['aliases']['full'], list(block_ids))).fetchall()
    return {r['block_id']: r['ordinal'] for r in rows}


def read_blocks(con, nav, header, *, start=0, end=0, block_ids=(),
                missing_block_error='annotation_representation_stale'):
    if start == end and not block_ids:
        return []
    name = header['aliases']['full']
    rows = con.execute('SELECT b.block_id,b.ordinal,b.view_name,b.fragment_count,b.payload_hash,b.payload,'
                       'COALESCE((SELECT jsonb_object_agg(m.fragment_id,m.payload_hash) '
                       'FROM workflow.source_read_block_fragments m WHERE (m.views_id,m.view_name,m.block_id)='
                       "(b.views_id,b.view_name,b.block_id)),'{}'::jsonb) AS members "
                       'FROM workflow.source_read_blocks b WHERE b.views_id=%s AND b.view_name=%s AND '
                       '((b.ordinal >= %s AND b.ordinal < %s) OR b.block_id=ANY(%s)) ORDER BY b.ordinal',
                       (nav['root'], name, start, end, list(block_ids))).fetchall()
    if set(range(start, end)) - {r['ordinal'] for r in rows}:
        fail('annotation_representation_stale')
    if set(block_ids) - {r['block_id'] for r in rows}:
        fail(missing_block_error)
    membership = {}
    for r in rows:
        if len(r['members']) != r['fragment_count'] or r['members'].keys() != block_fragments(r['payload']):
            fail('annotation_integrity_failed')
        for fid, digest in r['members'].items():
            membership.setdefault(fid, {})[r['block_id']] = digest
    ids = set(membership)
    read_ids = {r['block_id'] for r in rows}
    fragments = con.execute('SELECT fragment_id,ordinal,views,blocks,payload_hash,payload '
                            'FROM workflow.source_read_fragments WHERE views_id=%s AND fragment_id=ANY(%s)',
                            (nav['root'], list(ids))).fetchall()
    by_id = {}
    for value in fragments:
        fid = value['fragment_id']
        members = membership[fid]
        if (value['payload_hash'] != stable_hash({k:value[k] for k in ('ordinal','views','blocks','payload')}) or
                set(members.values()) != {value['payload_hash']} or value['payload'].get('fragment_id') != fid or
                set(value['blocks'].get(name, ())) & read_ids != members.keys()):
            fail('annotation_integrity_failed')
        by_id[fid] = value['payload']
    if by_id.keys() != ids:
        fail('annotation_integrity_failed')
    result = []
    for r in rows:
        block = r['payload'][0]
        if (block['block_id'] != r['block_id'] or r['payload_hash'] != stable_hash(
                {k:r[k] for k in ('view_name','block_id','ordinal','fragment_count','payload')})):
            fail('annotation_integrity_failed')
        block['locations'] = [{'page':by_id[fid].get('source_page'), 'locator':by_id[fid].get('source_locator')}
                              for fid in block['source_fragment_ids']]
        result.append(block)
    return result


def page(con, nav, header, *, block=None, position=None, before=None):
    total = nav['total']
    if block:
        target = ordinals(con, nav, header, [block]).get(block)
        if target is None:
            fail('annotation_source_block_missing')
    else:
        target = position if position is not None else 0
    if type(target) is not int or target < 0 or target >= max(1, total):
        fail('annotation_source_position_invalid')
    start, limit = target, total
    if before is not None:
        if block or position is not None or type(before) is not int or not 0 < before <= total:
            fail('annotation_source_position_invalid')
        start, limit = max(0, before - SIZE), before
    elif block:
        # A direct link still opens in the context of its section.
        starts = sorted({0, *nav['section_starts'], total})
        start = max(max(p for p in starts if p <= target), target - SIZE // 3)
        limit = next((p for p in starts if p > target), total)
    end = min(start + SIZE, limit)
    previous = max(0, start - SIZE) if start else None
    return {'source_window': {'start':start,'end':end,'total':total,'previous_start':previous},
            'blocks':read_blocks(con, nav, header, start=start,end=end),
            'proposed_contents':nav['headings'],'source_pages':nav['pages'],
            'contents_positions': {heading['block_id']: ordinal
                                   for heading, ordinal in zip(nav['headings'], nav['section_starts'])}}


def exact_fragments(store, con, row, nav, header, block_ids):
    """Return original mapped fragments through the existing verified 026 reader."""
    if not block_ids:
        return None
    source = {**row['source_identity'], KEY: {'version':'prepared-source-extraction-v1',
              'source':row['source_identity'], 'record_hash':row['extraction_hash'],
              'fragments_hash':header['fragments_hash'], 'extractor_contract':header['extractor_contract']},
              '_review_source_ref': {'layout':1,'views_id':nav['root'],'header_hash':nav['root_hash'],
                                     'extraction_hash':row['extraction_hash']}}
    return FormationTaskStore(store).read_review_source(source, objects=[{'block_id':b} for b in block_ids], con=con)
