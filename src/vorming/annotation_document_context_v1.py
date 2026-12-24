"""Guideline-wide source selections. A field version proposes, never applies, context."""
from uuid import uuid4

from src.integrity_kernel import stable_hash
from src.vorming import annotation_editor_read_v1 as editor
from src.vorming import annotation_source_window_v1 as source
from src.vorming.annotation_write_guard_v1 import lock_current_source
from src.vorming.human_annotation_contract_v1 import DOCUMENT_ROLES, fail
from src.vorming.human_annotation_preview_v1 import validate_ranges
from src.vorming.human_annotation_suggestion_v1 import BASIS
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from src.workflows.workflow_transaction_v1 import workflow_transaction

_POSITION = ('block_id', 'start', 'end')
_SOURCE = ('snapshot_id', 'working_revision_id', 'extraction_hash', 'normalization')
_COMMAND = ('snapshot_id', 'role', 'revision', 'actor_id', 'basis', 'ranges', 'command_id')


def _position(anchor):
    return {key: anchor[key] for key in _POSITION}


def _digest(record):
    return stable_hash({key: record[key] for key in _COMMAND})


def _check_record(record):
    if (record['request_hash'] != _digest(record) or record['role'] not in DOCUMENT_ROLES
            or set(record['basis']) - {'review'} != set(BASIS)
            or ('review' in record['basis'] and record['basis']['review'] not in ('absent', 'confirmed'))
            or (record['basis'].get('review') == 'absent' and record['ranges']) or type(record['basis']['generation']) is not int
            or not isinstance(record['basis']['objects_revision'], str)):
        fail('annotation_integrity_failed')


def current_field(con, row, role, *, store):
    """Read only the target field in the editor's authenticated source transaction."""
    if row['class'] != 'richtlijn' or role not in DOCUMENT_ROLES:
        fail('annotation_selection_invalid')
    record = store.document_context.latest(con, row['snapshot_id'], role)
    if not record:
        return {'revision': 0, 'ranges': []}
    _check_record(record)
    if any(record['basis'][key] != row[key] for key in _SOURCE):
        fail('annotation_representation_stale')
    field = {'revision': record['revision'], 'ranges': record['ranges']}
    if record['basis'].get('review') == 'confirmed':
        field['confirmed'] = True
    if 'review' in record['basis'] and not record['ranges']:
        field['absent'] = True
    return field


def _witnesses(role, ranges, blocks):
    # Reuse the card's literal, grapheme and duplicate checks. Only the positions
    # and quote digests are retained. The field owns the role.
    checked = validate_ranges([{**a, 'role': role} for a in ranges], blocks)
    return [{**_position(a), 'quote_sha256': a['quote_sha256']} for a in checked]


def _project(role, ranges, blocks):
    return [{**_position(a), 'quote': editor.literal_quote(a, blocks), 'role': role} for a in ranges]


def read(console, *, actor_id, snapshot_id):
    if not isinstance(snapshot_id, str) or not 1 <= len(snapshot_id) <= 512 or '\x00' in snapshot_id:
        fail('annotation_command_invalid')
    with editor.capture_source(console, actor_id, snapshot_id) as (con, row, nav, header):
        fields = {role: current_field(con, row, role, store=console.workflow_document_store)
                  for role in DOCUMENT_ROLES}
        ids = {a['block_id'] for field in fields.values() for a in field['ranges']}
        blocks = {b['block_id']: b for b in source.read_blocks(con, nav, header, block_ids=ids)}
        basis = editor.captured_basis(console, con, row)
    for role, field in fields.items():
        field['ranges'] = _project(role, field['ranges'], blocks)
    return {'snapshot_id': snapshot_id, 'basis': basis, 'fields': fields}


def _check_request(request):
    if not isinstance(request, dict) or set(request) != set(_COMMAND) - {'actor_id'}:
        fail('annotation_command_invalid')
    basis, ranges = request['basis'], request['ranges']
    for key, limit in (('snapshot_id', 512), ('command_id', 128)):
        token = request[key]
        if not isinstance(token, str) or not 1 <= len(token) <= limit or '\x00' in token:
            fail('annotation_command_invalid')
    if (request['role'] not in DOCUMENT_ROLES or type(request['revision']) is not int
            or not 0 <= request['revision'] < 2**63 - 1
            or not isinstance(ranges, list) or len(ranges) > 256):
        fail('annotation_selection_invalid')
    if (not isinstance(basis, dict) or set(basis) != set(BASIS)
            or type(basis['generation']) is not int or basis['generation'] < 0
            or any(not isinstance(basis[key], str) for key in (*_SOURCE, 'objects_revision'))
            or basis['snapshot_id'] != request['snapshot_id']):
        fail('annotation_suggestion_stale')
    for anchor in ranges:
        if (not isinstance(anchor, dict) or set(anchor) != {*_POSITION, 'quote'}
                or not isinstance(anchor['block_id'], str) or '\x00' in anchor['block_id']
                or not isinstance(anchor['quote'], str) or not anchor['quote'].strip()):
            fail('annotation_anchor_invalid')


def save(console, *, actor_id, request):
    if not isinstance(request, dict):
        fail('annotation_command_invalid')
    request = request.copy()
    absent = request.pop('absent', False)
    _check_request(request)
    if type(absent) is not bool or (absent and request['ranges']):
        fail('annotation_command_invalid')
    sid, role, basis = request['snapshot_id'], request['role'], request['basis']
    store = console.workflow_document_store
    captured = editor.source_for_anchors(
        console, actor_id=actor_id, snapshot_id=sid, extraction_hash=basis['extraction_hash'],
        normalization=basis['normalization'], block_ids={a['block_id'] for a in request['ranges']})
    if not captured or captured['row']['class'] != 'richtlijn':
        fail('annotation_selection_invalid')
    blocks = {b['block_id']: b for b in captured['blocks']}
    ranges = _witnesses(role, request['ranges'], blocks)
    record = {**request, 'actor_id': actor_id, 'revision': request['revision'] + 1, 'ranges': ranges}
    if absent:
        record['basis'] = {**basis, 'review': 'absent'}
    record['request_hash'] = _digest(record)
    result = {'revision': record['revision'], 'ranges': _project(role, ranges, blocks)}
    with console._store_write_lock(), workflow_transaction(store) as con:
        lock_current_source(console, con, actor_id, sid, document_context=True)
        row = editor.locked_source(console, con, actor_id, sid)
        if row['class'] != 'richtlijn' or any(basis[key] != row[key] for key in _SOURCE):
            fail('annotation_representation_stale')
        receipt = store.document_context.receipt(con, sid, request['command_id'])
        if receipt:
            if receipt['request_hash'] != record['request_hash']:
                fail('annotation_command_conflict')
            return result
        current = editor.captured_basis(console, con, row, basis['objects_revision'])
        # Unrelated card edits may advance generation while a field is selected.
        # They cannot change this field's own revision or the pinned source.
        if (basis['generation'] > current['generation']
                or basis['objects_revision'] != current['objects_revision']):
            fail('annotation_suggestion_stale')
        draft = current_field(con, row, role, store=store)
        if draft.get('confirmed') or draft['revision'] != request['revision']:
            fail('annotation_write_conflict')
        store.document_context.append(con, record)
    return result


def confirm(console, *, actor_id, request):
    """Seal the three reviewed drafts together, retaining every referenced version."""
    if not isinstance(request, dict) or set(request) != {'snapshot_id', 'basis', 'revisions'}:
        fail('annotation_command_invalid')
    sid, basis, revisions = request['snapshot_id'], request['basis'], request['revisions']
    if (not isinstance(sid, str) or not 1 <= len(sid) <= 512 or '\x00' in sid
            or not isinstance(revisions, dict) or set(revisions) != set(DOCUMENT_ROLES)
            or any(type(n) is not int or n < 1 for n in revisions.values())
            or not isinstance(basis, dict) or set(basis) != set(BASIS)
            or type(basis['generation']) is not int):
        fail('annotation_command_invalid')
    store = console.workflow_document_store
    with console._store_write_lock(), workflow_transaction(store) as con:
        lock_current_source(console, con, actor_id, sid, document_context=True)
        row = editor.locked_source(console, con, actor_id, sid)
        fields = {role: current_field(con, row, role, store=store) for role in DOCUMENT_ROLES}
        if any(f.get('confirmed') for f in fields.values()):
            if all(f.get('confirmed') and f['revision'] == revisions[role] + 1
                   and store.document_context.latest(con, sid, role)['basis'] == {**basis, 'review': 'confirmed'}
                   for role, f in fields.items()):
                return {'confirmed': True}
            fail('annotation_write_conflict')
        if basis != editor.captured_basis(console, con, row, basis.get('objects_revision')):
            fail('annotation_suggestion_stale')
        for role, draft in fields.items():
            if draft['revision'] != revisions[role] or not (draft['ranges'] or draft.get('absent')):
                fail('annotation_write_conflict')
        for role, draft in fields.items():
            record = dict(snapshot_id=sid, role=role, revision=draft['revision'] + 1,
                          actor_id=actor_id, basis={**basis, 'review': 'confirmed'},
                          ranges=draft['ranges'], command_id=str(uuid4()))
            store.document_context.append(con, {**record, 'request_hash': _digest(record)})
    return {'confirmed': True}


def _check_link(link, record):
    if not record or _position(link) not in [_position(a) for a in record['ranges']]:
        fail('annotation_suggestion_stale')


def validate_links(con, snapshot_id, links, previous, *, store):
    """Under the ordinary document lock, keep old decisions pinned and check new ones."""
    if not links:
        return
    versions = {}
    for record in store.document_context.linked_versions(con, snapshot_id, links):
        _check_record(record)
        versions[record['role'], record['revision']] = record
    for link in links:
        record = versions.get((link['role'], link['revision']))
        _check_link(link, record)
        if link not in previous and link['revision'] != record['current_revision']:
            fail('annotation_suggestion_stale')


def validate_history(records, versions, fragments):
    """Check all stored versions and exact references, including superseded decisions."""
    if not records and not any(v['payload'].get('document_links') for v in versions):
        return
    blocks = {b['block_id']: b for b in semantic_source_blocks(fragments)}
    index = {}
    for record in sorted(records, key=lambda r: r['revision']):
        _check_record(record)
        role, revision = record['role'], record['revision']
        ranges = record['ranges']
        if (revision > 1 and (role, revision - 1) not in index
                or _witnesses(role, _project(role, ranges, blocks), blocks) != ranges):
            fail('annotation_integrity_failed')
        index[role, revision] = record
    sealed = [r for r in records if r['basis'].get('review') == 'confirmed']
    if sealed:
        if len(sealed) != len(DOCUMENT_ROLES) or {r['role'] for r in sealed} != set(DOCUMENT_ROLES):
            fail('annotation_integrity_failed')
        for record in sealed:
            role, rev = record['role'], record['revision']
            draft = index.get((role, rev - 1))
            if (not draft or (role, rev + 1) in index or draft['ranges'] != record['ranges']
                    or not (draft['ranges'] or draft['basis'].get('review') == 'absent')
                    or record['basis'] != sealed[0]['basis'] or record['actor_id'] != sealed[0]['actor_id']):
                fail('annotation_integrity_failed')
    for card in versions:
        for link in card['payload'].get('document_links', []):
            _check_link(link, index.get((link['role'], link['revision'])))
