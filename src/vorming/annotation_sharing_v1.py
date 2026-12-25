"""One explicitly confirmed, versioned passage on selected guideline cards."""

from src.integrity_kernel import stable_hash
from src.vorming import annotation_editor_read_v1 as editor
from src.vorming import annotation_source_window_v1 as source
from src.vorming.annotation_document_context_v1 import current_field
from src.vorming.annotation_write_guard_v1 import lock_current_source
from src.vorming.human_annotation_contract_v1 import (
    CONTEXT_BINDING_FIELDS,
    DOCUMENT_ROLES,
    ROLE_MAP,
    card_reference,
    fail,
    relationship_id,
    selection_block_ids,
    shareable,
    valid_shared_range,
)
from src.vorming.human_annotation_preview_v1 import witnessed_selection
from src.vorming.human_annotation_suggestion_v1 import BASIS
from src.vorming.source_bound_fields_v3 import CONTEXT_FIELDS
from src.workflows.workflow_transaction_v1 import workflow_transaction

PREFIX = 'share-v1:'
_POSITION = ('block_id', 'start', 'end')


def _position(anchor):
    return {key: anchor[key] for key in _POSITION}


def _links(payload):
    return [a for a in payload['ranges'] if 'shared' in a]


def bindings(card):
    return {a['relationship_id']: a for a in _links(card)} if card else {}


def unchanged(previous, payload):
    """Ordinary saves may retain links, never invent, replace or detach one."""
    if bindings(previous) != bindings(payload):
        fail('annotation_client_contract_stale')
    if any(not valid_shared_range(payload, a) for a in _links(payload)):
        fail('annotation_relationship_invalid')


def verify(payloads, load):
    """Check all projections against the immutable source version, never its latest head."""
    links = [(payload, anchor) for payload in payloads for anchor in _links(payload)]
    if not links:
        return
    refs = [card_reference(a['shared'], with_index=True) for _, a in links]
    originals = load({(ref['annotation_id'], ref['revision']) for ref in refs})
    for (target, link), ref in zip(links, refs):
        original = originals.get((ref['annotation_id'], ref['revision']))
        if not original or original['status'] != 'ready' or ref['index'] >= len(original['ranges']):
            fail('annotation_relationship_invalid')
        anchor = original['ranges'][ref['index']]
        # A legacy 'condition' does not distinguish applicability from definition scope.
        if (not shareable(original, anchor) or not valid_shared_range(target, link)
                or not anchor.get('tasks') and target['object_type'] != original['object_type']
                or anchor.get('shared', ref) != ref
                or any(anchor.get(k) != link.get(k) for k in (*_POSITION, 'quote_sha256', 'role',
                                                               'evidence_function', 'tasks'))):
            fail('annotation_relationship_invalid')


def _validate(request):
    keys = {'snapshot_id', 'command_id', 'basis', 'source', 'targets', 'action'}
    if not isinstance(request, dict) or request.get('action') not in ('link', 'replace', 'unlink'):
        fail('annotation_command_invalid')
    if request['action'] == 'replace':
        keys.add('replacement')
        new = request.get('replacement')
        if (not isinstance(new, dict) or set(new) != {*_POSITION, 'quote'}
                or not isinstance(new['block_id'], str) or not isinstance(new['quote'], str)
                or not new['quote'].strip() or '\x00' in new['block_id']
                or type(new['start']) is not int or type(new['end']) is not int):
            fail('annotation_anchor_invalid')
    if set(request) != keys:
        fail('annotation_command_invalid')
    basis = request['basis']
    if (not isinstance(basis, dict) or set(basis) != set(BASIS)
            or type(basis['generation']) is not int or basis['generation'] < 0
            or any(not isinstance(basis[k], str) for k in BASIS if k != 'generation')
            or basis['snapshot_id'] != request['snapshot_id']):
        fail('annotation_representation_stale')
    for key, limit in (('snapshot_id', 512), ('command_id', 128)):
        token = request[key]
        if not isinstance(token, str) or not 1 <= len(token) <= limit or '\x00' in token:
            fail('annotation_command_invalid')
    targets = request['targets']
    if not isinstance(targets, list) or not targets:
        fail('annotation_command_invalid')
    ids = {card_reference(t)['annotation_id'] for t in targets}
    if len(ids) != len(targets):
        fail('annotation_relationship_duplicate')
    card_reference(request['source'], with_index=True)
    return ids


def _check_action(request, ids, cards, members):
    ref = request['source']
    owner = ref['annotation_id']
    action = request['action']
    for target in [ref, *request['targets']]:
        row = cards.get(target['annotation_id'])
        if not row or row['revision'] != target['revision']:
            fail('annotation_write_conflict')
    origin = cards[owner]['payload']
    if (origin['status'] != 'ready' and action != 'unlink') or ref['index'] >= len(origin['ranges']):
        fail('annotation_suggestion_stale')
    anchor = origin['ranges'][ref['index']]
    if not shareable(origin, anchor):
        fail('annotation_relationship_invalid')
    pin = anchor.get('shared')
    if action == 'link':
        if (not pin and (owner not in ids or len(ids) < 2)) or (pin and owner in ids):
            fail('annotation_relationship_invalid')
    elif not pin or (action == 'unlink' and ids != {owner}):
        fail('annotation_relationship_invalid')
    elif action == 'replace':
        if members(pin) != ids:
            fail('annotation_write_conflict')
        if _position(anchor) == _position(request['replacement']):
            fail('annotation_range_duplicate')
    return anchor


def _bind_field(selection, role, previous, new):
    # Match the card's context binding. Never replace an unrelated manual field.
    field = CONTEXT_BINDING_FIELDS.get(role)
    evidence = selection.get('field_evidence', {}).get(field)
    if not evidence or evidence.get('core'):
        return
    if evidence.get('span') != previous:
        return
    selection['field_evidence'][field] = (
        {'span': _position(new), 'quote': new['quote'], 'missing_reason': None}
        if new else {'span': None, 'missing_reason': 'uncertain'})


def _protect_fields(selection, removed):
    """A manual subspan may still be covered by another member of the same card."""
    def covers(anchor, field, span):
        return ((anchor['role'] == 'core' or ROLE_MAP[anchor['role']] in CONTEXT_FIELDS.get(field, ()))
                and anchor['block_id'] == span['block_id']
                and anchor['start'] <= span['start'] < span['end'] <= anchor['end'])

    for field, value in selection.get('field_evidence', {}).items():
        span = value.get('span')
        if (span and covers(removed, field, span)
                and not any(covers(a, field, span) for a in selection['ranges'])):
            fail('annotation_shared_field_invalid')


def _edit(request, card, anchor, blocks):
    payload = card['payload']
    if not shareable(payload, anchor):
        fail('annotation_relationship_invalid')
    selection = witnessed_selection(payload, blocks)
    ranges = selection['ranges']
    source_ref = request['source']
    pin = anchor.get('shared')
    if request['action'] == 'link':
        if card['annotation_id'] == source_ref['annotation_id']:
            linked = ranges[source_ref['index']]
        else:
            linked = {**anchor, 'quote': editor.literal_quote(anchor, blocks)}
            del linked['quote_sha256']
            ranges.append(linked)
            if linked['role'] == 'evidence':
                selection['evidence_not_applicable'] = False
            _bind_field(selection, anchor['role'], None, linked)
        linked['shared'] = pin or source_ref
    else:
        linked = next((a for a in ranges if a.get('shared') == pin), None)
        if not linked:
            fail('annotation_write_conflict')
        new = request.get('replacement')
        _bind_field(selection, linked['role'], _position(linked), new)
        if new is None:
            ranges.remove(linked)
            _protect_fields(selection, anchor)
            # Retain v2 when this was the last relationship on a fieldless draft.
            if 'field_evidence' not in selection:
                selection.setdefault('recommendation_semantics', None)
            return selection
        # The confirmed successor on the initiating card owns the new selection.
        linked.update(new, shared={**source_ref, 'revision': source_ref['revision'] + 1})
        _protect_fields(selection, anchor)
    linked['relationship_id'] = relationship_id(card['annotation_id'], linked)
    return selection


def _apply_context(selection, role, field, blocks, annotation_id):
    """Keep local overrides and confirmed context mutually exclusive under the card lock."""
    if not field.get('confirmed') or not field['ranges']:
        return
    links = selection.get('document_links', [])
    prior = [link for link in links if link['role'] == role]
    if any(not link['accepted'] or link['revision'] != field['revision'] for link in prior):
        return
    ranges = selection['ranges']
    local = [r for r in ranges if r['role'] == role
             and not any(_position(r) == _position(link) for link in prior)]
    if local:
        for link in prior:
            old = next(r for r in ranges if r['role'] == role and _position(r) == _position(link))
            ranges.remove(old)
            _bind_field(selection, role, _position(old), local[0])
            _protect_fields(selection, old)
            links.remove(link)
    elif not prior:
        for span in field['ranges']:
            anchor = dict(_position(span), role=role, quote=editor.literal_quote(span, blocks))
            anchor['relationship_id'] = relationship_id(annotation_id, anchor)
            ranges.append(anchor)
            selection.setdefault('document_links', []).append(dict(
                _position(span), role=role, revision=field['revision'], accepted=True))


def apply(console, *, actor_id, request, write):
    ids = _validate(request)
    sid, basis = request['snapshot_id'], request['basis']
    store = console.workflow_document_store
    history = store.annotation_sharing
    # Keep one ordinary command receipt per changed card. The common prefix
    # detects reuse of an action ID with another actor, selection or target set.
    prefix = PREFIX + stable_hash(request['command_id'])[:32] + ':'
    digest = stable_hash([actor_id, request])
    commands = [f'{prefix}{digest}:{i}' for i in range(len(ids))]
    with console._store_write_lock(), workflow_transaction(store) as con:
        lock_current_source(console, con, actor_id, sid)
        row = editor.locked_source(console, con, actor_id, sid)
        if row['class'] != 'richtlijn' or row['source_identity'] is None:
            fail('annotation_selection_invalid')
        previous = history.receipts(con, sid, prefix)
        if previous:
            if ([r['command_id'] for r in previous] != commands
                    or any(row['result']['annotation_id'] != target['annotation_id']
                           or row['result']['revision'] != target['revision'] + 1
                           or row['result']['generation'] != basis['generation'] + i
                           for i, (row, target) in enumerate(zip(previous, request['targets']), 1))):
                fail('annotation_command_conflict')
            return {'generation': previous[-1]['result']['generation'], 'entries': [r['result'] for r in previous]}
        current = editor.captured_basis(console, con, row, basis['objects_revision'])
        if current['generation'] != basis['generation']:
            fail('annotation_write_conflict')
        if current != basis:
            fail('annotation_representation_stale')
        cards = history.heads(con, sid, ids | {request['source']['annotation_id']})
        anchor = _check_action(request, ids, cards, lambda pin: history.members(con, sid, pin))
        def load(refs):
            return history.originals(con, sid, refs)

        verify([c['payload'] for c in cards.values()], load)
        index = source.navigation(con, row)
        if not index:
            fail('annotation_representation_stale')
        block_ids = set().union(*(selection_block_ids(c['payload']) for c in cards.values()))
        field = {}
        if anchor['role'] in DOCUMENT_ROLES and request['action'] != 'replace':
            field = current_field(con, row, anchor['role'], store=store)
            if field.get('confirmed'):
                block_ids.update(span['block_id'] for span in field['ranges'])
        blocks = {b['block_id']: b for b in source.read_blocks(con, *index, block_ids=block_ids)}
        generation, frontier = basis['generation'], basis['objects_revision']
        entries = []
        for target, command in zip(request['targets'], commands):
            card = cards[target['annotation_id']]
            selection = _edit(request, card, anchor, blocks)
            if request['action'] == 'unlink' or target['annotation_id'] != request['source']['annotation_id']:
                _apply_context(selection, anchor['role'], field, blocks, card['annotation_id'])
            result = write(console, actor_id=actor_id, snapshot_id=sid, command_id=command,
                           annotation_id=card['annotation_id'], expected_revision=card['revision'],
                           expected_generation=generation, expected_objects_revision=frontier,
                           extraction_hash=basis['extraction_hash'], normalization=basis['normalization'],
                           selection=selection)
            entries.append(result)
            generation = result['generation']
            frontier = result.get('objects_revision', frontier)
        verify([c['payload'] for c in history.heads(con, sid, ids).values()], load)
        return {'generation': generation, 'entries': entries}
