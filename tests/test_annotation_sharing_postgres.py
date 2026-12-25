"""MET-313. Explicit use of one confirmed passage across guideline cards.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash
from src.publication.canonical_publication_postgres_v1 import (
    PostgresCanonicalPublicationStore,
)
from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError
from src.vorming import annotation_editor_read_v1 as editor
from src.vorming import human_annotation_v1 as annotation
from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
from tests.postgres_support import database, install_schema
from tests.production_support import production_application, restart_production
from tests.test_annotation_document_context_build import (
    CHECK,
    POPULATION,
    RECORD,
    card,
    confirm,
    span,
)
from tests.test_human_annotation_postgres import anchor
from tests.test_human_annotation_review_postgres import execute_build

THIRD = 'Informeer de patiënt.'
CONDITION = 'Alleen bij roodheid.'
REVISED = 'Alleen bij aanhoudende roodheid.'
WHY = 'Vroege herkenning helpt schade voorkomen.'
EXCEPTION = 'Tenzij registratie al heeft plaatsgevonden.'


def prepare_document(production_console, tmp_path, paragraphs):
    console = production_console(root=tmp_path)
    actor = console.create_account(username='annotator', password='fixture-only', roles=('researcher',))['account_id']
    reviewer = console.create_account(username='reader', password='fixture-only', roles=('reviewer',))['account_id']
    body = ''.join(f'<p>{text}</p>' for text in paragraphs)
    sid = console.receive_source(
        actor_id=actor, filename='context.html', data=f'<html><body>{body}</body></html>'.encode(),
        content_type='text/html', ingest_kind='new', title='Synthetische richtlijn voor huidzorg',
        version='1', date='2026-12-17', live_url='', class_='richtlijn', family='test',
        named_reviewers=[reviewer])['snapshot_id']
    scope = {'actor_id': actor, 'snapshot_id': sid}
    view = annotation.prepare(console, **scope, expected_revision=console.objects_revision(sid))
    return console, scope, view


@pytest.fixture
def guideline(production_console, tmp_path):
    paragraphs = (POPULATION, CHECK, RECORD, THIRD, CONDITION, REVISED, WHY, EXCEPTION)
    console, scope, view = prepare_document(production_console, tmp_path, paragraphs)
    actor = scope['actor_id']
    fields = {'population': confirm(console, scope, view, 'population', POPULATION)}
    for statement in (CHECK, RECORD, THIRD):
        command = card(view, statement, None, fields)
        selection = command['selection']
        if statement == CHECK:
            selected = anchor(view, CONDITION, role='condition')
            selection['ranges'] += [selected, dict(anchor(view, WHY, role='evidence', function='explains'), tasks=['K08'])]
            selection['field_evidence']['condition_span'] = {
                'span': span(selected), 'quote': CONDITION, 'missing_reason': None}
        elif statement == RECORD:
            selection['ranges'].append(anchor(view, EXCEPTION, role='exception'))
        annotation.save(console, actor_id=actor, **command)
        view = annotation.overview(console, **scope)
    return console, scope, view


def action(console, scope, *, source=0, role='condition', targets=(0, 1), operation='link', replacement=None):
    page = editor.cards(console, **scope, sharing=True)
    cards = page['entries']
    refs = [{k: entry[k] for k in ('annotation_id', 'revision')} for entry in cards]
    item = next(a for a in cards[source]['shareable'] if a['role'] == role)
    request = {'snapshot_id': scope['snapshot_id'], 'command_id': str(uuid4()), 'action': operation,
               'basis': page['basis'], 'source': {**refs[source], 'index': item['index']},
               'targets': [refs[n] for n in targets]}
    if replacement:
        request['replacement'] = {**span(replacement), 'quote': replacement['quote']}
    return request


def role(entry, name):
    return next(a for a in entry['ranges'] if a['role'] == name)


def history(console, sid):
    with console.workflow_document_store._connect() as con:
        return con.execute('SELECT * FROM workflow.annotation_versions WHERE snapshot_id=%s ORDER BY recorded_at,annotation_id',
                           (sid,)).fetchall()


def test_versioned_sharing_rebuild_and_local_unlink(guideline):
    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    original = history(console, sid)
    first = action(console, scope)
    annotation.share(console, actor_id=actor, request=first)
    annotation.share(console, actor_id=actor, request=action(console, scope, role='evidence'))
    console = restart_production(console)
    a, b, c = annotation.overview(console, **scope)['entries']
    assert c == view['entries'][2]
    assert role(a, 'condition')['shared'] == role(b, 'condition')['shared'] == first['source']
    assert role(a, 'evidence')['shared'] == role(b, 'evidence')['shared']
    assert role(b, 'exception')['quote'] == EXCEPTION
    execute_build(console, actor, sid)
    before = {o['content']['clean_text']: o for o in console.snapshot_objects(sid)
              if o.get('metadata', {}).get('human_annotation')}
    replacement = action(console, scope, operation='replace', replacement=anchor(view, REVISED))
    with pytest.raises(ConsoleError, match='annotation_write_conflict'):
        annotation.share(console, actor_id=actor, request={**replacement, 'targets': replacement['targets'][:1]})
    answer = annotation.share(console, actor_id=actor, request=replacement)
    console = restart_production(console)
    assert annotation.share(console, actor_id=actor, request=replacement) == answer
    changed_a, changed_b, third = annotation.overview(console, **scope)['entries']
    assert third == c
    assert role(changed_a, 'condition')['shared'] == role(changed_b, 'condition')['shared'] == {
        **first['source'], 'revision': changed_a['revision']}
    assert role(changed_b, 'exception') == role(b, 'exception')
    assert history(console, sid)[:len(original)] == original
    execute_build(console, actor, sid)
    after = {o['content']['clean_text']: o for o in restart_production(console).snapshot_objects(sid)
             if o.get('metadata', {}).get('human_annotation')}
    assert set(before) == set(after) == {CHECK, RECORD, THIRD}
    assert before[THIRD]['object_version'] == after[THIRD]['object_version']
    for statement in (CHECK, RECORD):
        assert before[statement]['object_version'] != after[statement]['object_version']
        for built, condition in [(before, CONDITION), (after, REVISED)]:
            bound = built[statement]['metadata']['source_bound_context']['entries']
            assert {a['text'] for a in bound} == {POPULATION, condition, WHY} | (
                {EXCEPTION} if statement == RECORD else set())
            assert all(a['source_mapping'] and a['span'] == span(anchor(view, a['text'])) for a in bound)
        proof = after[statement]['metadata']['human_annotation']
        assert role(proof, 'condition')['shared'] == role(changed_a, 'condition')['shared']
    unlink = action(console, scope, source=1, operation='unlink', targets=(1,))
    annotation.share(console, actor_id=actor, request=unlink)
    final_a, final_b, final_c = annotation.overview(restart_production(console), **scope)['entries']
    assert final_a == changed_a and final_c == c
    assert all(a['role'] != 'condition' for a in final_b['ranges'])
    assert final_b['field_evidence']['condition_span']['span'] is None
    assert role(final_b, 'evidence') == role(b, 'evidence') and role(final_b, 'exception') == role(b, 'exception')


def edit_card(console, scope, view, entry):
    from src.vorming.human_annotation_preview_v1 import witnessed_selection

    blocks = {b['block_id']: b for b in view['blocks']}
    row, = [r for r in history(console, scope['snapshot_id']) if r['annotation_id'] == entry['annotation_id']
            and r['revision'] == entry['revision']]
    return dict(scope, command_id=str(uuid4()), annotation_id=entry['annotation_id'],
                expected_revision=entry['revision'], expected_generation=view['generation'],
                extraction_hash=view['extraction_hash'], normalization=view['normalization'],
                selection=witnessed_selection(row['payload'], blocks))


@pytest.mark.parametrize('removed', [0, 1], ids=['source', 'recipient'])
def test_ordinary_withdrawal_only_detaches_that_card(guideline, removed):
    console, scope, _ = guideline
    sid = scope['snapshot_id']
    link = action(console, scope)
    annotation.share(console, actor_id=scope['actor_id'], request=link)
    view = annotation.overview(console, **scope)
    entries = view['entries']
    request = edit_card(console, scope, view, entries[removed])
    assert role(request['selection'], 'condition')['shared'] == link['source']
    request['selection']['status'] = 'withdrawn'
    receipt = annotation.save(console, **request)
    console = restart_production(console)
    assert annotation.save(console, **request) == receipt
    current = annotation.overview(console, **scope)
    assert current['generation'] == view['generation'] + 1
    survivor = entries[1 - removed]
    assert [entry for entry in current['entries'] if entry['status'] != 'withdrawn'] == [survivor, entries[2]]
    store = console.workflow_document_store
    with store._connect() as con:
        assert store.annotation_sharing.members(con, sid, link['source']) == {survivor['annotation_id']}


@pytest.mark.parametrize('status', ['ready', 'draft'])
def test_linked_evidence_clears_not_applicable_on_target(guideline, status):
    console, scope, view = guideline
    request = edit_card(console, scope, view, view['entries'][1])
    request['selection'].update(status=status, evidence_not_applicable=True)
    annotation.save(console, **request)
    before = annotation.overview(console, **scope)['entries'][1]
    assert before['evidence_not_applicable'] is True
    link = action(console, scope, role='evidence')
    annotation.share(console, actor_id=scope['actor_id'], request=link)
    a, b, _ = annotation.overview(restart_production(console), **scope)['entries']
    assert b['status'] == status and b['evidence_not_applicable'] is False
    assert role(b, 'evidence')['shared'] == role(a, 'evidence')['shared'] == link['source']
    assert role(b, 'exception') == role(before, 'exception')


@pytest.mark.parametrize('order', [('condition', 'evidence'), ('evidence', 'condition')])
def test_shared_tasks_keep_same_passage_and_prevent_local_overwrite(guideline, order):
    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    request = edit_card(console, scope, view, view['entries'][0])
    selection = request['selection']
    role(selection, 'condition')['tasks'] = ['K04']
    selection['ranges'].remove(role(selection, 'evidence'))
    selection['ranges'].append(dict(anchor(view, CONDITION, role='evidence', function='explains'), tasks=['K08']))
    annotation.save(console, **request)
    for name in order:
        annotation.share(console, actor_id=actor, request=action(console, scope, role=name))

    console = restart_production(console)
    current = annotation.overview(console, **scope)
    a, b, c = current['entries']
    assert c == view['entries'][2]
    assert role(b, 'exception') == role(view['entries'][1], 'exception')
    expected = {'condition': ['K04'], 'evidence': ['K08']}
    for name, tasks in expected.items():
        assert role(a, name)['tasks'] == role(b, name)['tasks'] == tasks
        assert role(a, name)['shared'] == role(b, name)['shared']
    assert role(b, 'condition')['shared'] != role(b, 'evidence')['shared']

    # K09 is valid for this evidence role, but a local edit cannot alter a shared choice.
    before = history(console, sid)
    overwrite = edit_card(console, scope, current, b)
    role(overwrite['selection'], 'evidence')['tasks'] = ['K09']
    with pytest.raises(ConsoleError, match='annotation_client_contract_stale'):
        annotation.save(console, **overwrite)
    assert history(restart_production(console), sid) == before

    execute_build(console, actor, sid)
    built = {o['content']['clean_text']: o for o in console.snapshot_objects(sid)
             if o.get('metadata', {}).get('human_annotation')}
    for statement in (CHECK, RECORD):
        contexts = built[statement]['metadata']['source_bound_context']['entries']
        same = [item for item in contexts if item['span'] == span(anchor(view, CONDITION))]
        assert len(same) == 2 and all(item['source_mapping'] for item in same)
        assert {item['annotation_role']: item['tasks'] for item in same} == expected

    unlink = action(console, scope, operation='unlink', source=1, targets=(1,), role=order[1])
    annotation.share(console, actor_id=actor, request=unlink)
    unchanged, detached, third = annotation.overview(restart_production(console), **scope)['entries']
    assert unchanged == a and third == c
    assert role(detached, order[0]) == role(b, order[0])
    assert all(item['role'] != order[1] for item in detached['ranges'])


def test_share_rolls_back_after_actual_second_write_and_replays_once(guideline):
    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    request = action(console, scope)
    original = history(console, sid)
    # A real database failure at B, after A's version, head and receipt have been written.
    with console.workflow_document_store._connect() as con:
        con.execute("""CREATE FUNCTION reject_second() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF NEW.result->>'generation'='5' THEN RAISE EXCEPTION 'failure_at_b'; END IF;
            RETURN NEW; END $$""")
        con.execute('CREATE TRIGGER reject_second AFTER INSERT ON workflow.annotation_commands '
                    'FOR EACH ROW EXECUTE FUNCTION reject_second()')
    with pytest.raises(psycopg.errors.RaiseException, match='failure_at_b'):
        annotation.share(console, actor_id=actor, request=request)
    reopened = restart_production(console)
    assert history(reopened, sid) == original
    assert annotation.overview(reopened, **scope)['entries'] == view['entries']
    with console.workflow_document_store._connect() as con:
        assert con.execute('SELECT count(*) AS n FROM workflow.annotation_commands').fetchone()['n'] == 3
        con.execute('DROP TRIGGER reject_second ON workflow.annotation_commands')
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda kernel: annotation.share(kernel, actor_id=actor, request=request), [console, reopened])
    assert a == b and a['generation'] == 5
    with pytest.raises(ConsoleError, match='annotation_command_conflict'):
        annotation.share(console, actor_id=actor, request={**request, 'targets': request['targets'][::-1]})
    other = action(console, scope, targets=(2,))
    annotation.share(reopened, actor_id=actor, request=other)
    assert annotation.share(restart_production(console), actor_id=actor, request=request) == a
    assert len(history(console, sid)) == 6
    cards = annotation.overview(console, **scope)['entries']
    assert all(role(c, 'condition')['shared'] == request['source'] for c in cards)
    console.workflow_identity_store.update_roles(actor, ['publisher'])
    with pytest.raises(ConsoleError, match='researcher_role_required'):
        annotation.share(reopened, actor_id=actor, request=request)
    assert len(history(console, sid)) == 6


def test_http_requires_exact_confirmed_selection_and_protects_manual_work(guideline, production_app):
    console, scope, view = guideline
    sid = scope['snapshot_id']
    client = TestClient(production_app(console), base_url='https://testserver')
    assert client.post('/login', data={'username': 'annotator', 'password': 'fixture-only'},
                       follow_redirects=False).status_code == 303
    path = '/annotations/saved-cards'
    plain = client.get(path, params={'document': sid})
    assert plain.status_code == 200 and 'shareable' not in plain.json()['entries'][0]
    page = client.get(path, params={'document': sid, 'sharing': True, 'objects_revision': view['objects_revision']})
    assert page.status_code == 200 and 'no-store' in page.headers['cache-control']
    assert page.json()['basis']['objects_revision'] == view['objects_revision']
    assert [a['quote'] for a in page.json()['entries'][0]['shareable']] == [CONDITION, WHY]
    assert editor.cards(console, **scope, offset=1, limit=1, sharing=True)['entries'][0] == page.json()['entries'][1]
    request = action(console, scope)
    for index in (0, 1, 23):
        forged = {**request, 'source': {**request['source'], 'index': index}}
        assert client.post('/annotations/share', json=forged).status_code in (409, 422)
    stale = deepcopy(request)
    stale['targets'][1]['revision'] += 1
    assert client.post('/annotations/share', json=stale).status_code == 409
    wrong = deepcopy(request)
    wrong['basis']['extraction_hash'] = 'another-source'
    assert client.post('/annotations/share', json=wrong).status_code == 409
    assert len(history(console, sid)) == 3
    response = client.post('/annotations/share', json=request)
    assert response.status_code == 200, response.text
    assert client.post('/annotations/share', json=request).json() == response.json()
    replace = action(console, scope, operation='replace', replacement=anchor(view, REVISED))
    replace['replacement']['quote'] = 'Verzonnen.'
    assert client.post('/annotations/share', json=replace).status_code == 422
    assert len(history(console, sid)) == 5

    # A legitimate local correction may carry the exact binding, never mint or edit one.
    from src.vorming.human_annotation_preview_v1 import witnessed_selection
    blocks = {b['block_id']: b for b in view['blocks']}
    a, _, c = view['entries']
    payloads = {r['annotation_id']: r['payload'] for r in history(console, sid)}
    for which in ('drop', 'retarget', 'forge', 'retain'):
        aid = (c if which == 'forge' else a)['annotation_id']
        selection = witnessed_selection(payloads[aid], blocks)
        selection['status'] = 'draft'
        if which == 'drop':
            del role(selection, 'condition')['shared']
        elif which == 'retarget':
            role(selection, 'condition')['shared']['revision'] += 1
        elif which == 'forge':
            from src.vorming.human_annotation_contract_v1 import relationship_id
            fake = anchor(view, CONDITION, role='condition')
            fake.update(shared=request['source'], relationship_id=relationship_id(aid, fake))
            selection['ranges'].append(fake)
        data = {'snapshot_id': sid, 'command_id': str(uuid4()), 'annotation_id': aid, 'expected_generation': 5,
                    'expected_revision': 1 if which == 'forge' else 2, 'extraction_hash': view['extraction_hash'],
                    'normalization': view['normalization'], 'selection': selection}
        response = client.post('/annotations/api', json=data)
        assert response.status_code == (200 if which == 'retain' else 409)
    assert len(history(console, sid)) == 6
    draft = action(console, scope, targets=(2,))
    assert client.post('/annotations/share', json=draft).status_code == 409
    assert len(history(console, sid)) == 6
    newcomer = action(console, scope, source=1, role='exception', targets=(1, 0))
    assert client.post('/annotations/share', json=newcomer).status_code == 200
    updated = annotation.overview(restart_production(console), **scope)['entries']
    assert updated[0]['status'] == 'draft' and role(updated[0], 'exception')['quote'] == EXCEPTION
    assert updated[2] == c


def test_competing_changes_and_offline_restore_keep_exact_original(guideline):
    console, scope, view = guideline
    actor = scope['actor_id']
    request = action(console, scope)
    other = restart_production(console)
    linked = annotation.share(console, actor_id=actor, request=request)
    replacement = action(console, scope, operation='replace', replacement=anchor(view, REVISED))
    detach = action(console, scope, operation='unlink', source=1, targets=(1,))

    def submit(kernel, operation):
        try:
            return annotation.share(kernel, actor_id=actor, request=operation)
        except ConsoleError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, [console, other], [replacement, detach]))
    assert results.count('annotation_write_conflict') == 1
    before = annotation.overview(restart_production(console), **scope)['entries']
    a, b, c = before
    assert c == view['entries'][2]
    if isinstance(results[0], dict):
        assert role(a, 'condition')['shared'] == role(b, 'condition')['shared']
        assert role(a, 'condition')['quote'] == role(b, 'condition')['quote'] == REVISED
    else:
        assert role(a, 'condition')['quote'] == CONDITION
        assert all(r['role'] != 'condition' for r in b['ranges'])
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config))
    archive = adapter.export_state()
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        broken = deepcopy(archive)
        tables = broken['formation_recovery']['tables']
        victim = next(row for row in tables['annotation_versions']
                      if row['annotation_id'] == b['annotation_id'] and row['revision'] == 2)
        # Recompute the local digest. Only the relationship to the original is now wrong.
        role(victim['payload'], 'condition')['shared']['index'] = 3
        victim['payload_hash'] = stable_hash(victim['payload'])
        with pytest.raises(PublicationChainRecoveryError):
            target.restore_state(broken)
        target.assert_empty()
        changed_id = deepcopy(archive)
        receipt = next(row for row in changed_id['formation_recovery']['tables']['annotation_commands']
                       if row['result']['generation'] == 5)
        receipt['command_id'] += '9'
        with pytest.raises(PublicationChainRecoveryError):
            target.restore_state(changed_id)
        target.assert_empty()
        target.restore_state(archive)
        restored = production_application(console.root, config, runtime=console.runtime,
                                          source_store=console.source_store).state.operations_kernel
        assert annotation.overview(restored, **scope)['entries'] == before
        assert annotation.share(restored, actor_id=actor, request=request) == linked


def test_untyped_condition_cannot_turn_into_definition_scope(guideline):
    from src.vorming.human_annotation_preview_v1 import witnessed_selection

    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    blocks = {b['block_id']: b for b in view['blocks']}

    def change_type(current):
        row = next(r for r in history(console, sid) if r['annotation_id'] == current['annotation_id']
                   and r['revision'] == current['revision'])
        selection = witnessed_selection(row['payload'], blocks)
        selection.update(status='draft', object_type='definition')
        return annotation.save(console, **scope, command_id=str(uuid4()), annotation_id=row['annotation_id'],
                               expected_generation=annotation.overview(console, **scope)['generation'],
                               expected_revision=row['revision'], extraction_hash=view['extraction_hash'],
                               normalization=view['normalization'], selection=selection)

    change_type(view['entries'][2])
    before = history(console, sid)
    with pytest.raises(ConsoleError, match='annotation_relationship_invalid'):
        annotation.share(console, actor_id=actor, request=action(console, scope, targets=(0, 2)))
    assert history(console, sid) == before
    annotation.share(console, actor_id=actor, request=action(console, scope))
    linked = annotation.overview(console, **scope)['entries']
    with pytest.raises(ConsoleError, match='annotation_relationship_invalid'):
        change_type(linked[1])
    assert annotation.overview(restart_production(console), **scope)['entries'] == linked


@pytest.mark.parametrize('field', ['condition_span', 'scope_span'])
def test_partial_evidence_cannot_be_orphaned_by_unlink_or_replacement(guideline, field):
    from src.vorming.human_annotation_preview_v1 import witnessed_selection

    console, scope, view = guideline
    actor, sid = scope['actor_id'], scope['snapshot_id']
    annotation.share(console, actor_id=actor, request=action(console, scope))
    aid = view['entries'][1]['annotation_id']
    row = next(r for r in history(console, sid) if r['annotation_id'] == aid and r['revision'] == 2)
    selection = witnessed_selection(row['payload'], {b['block_id']: b for b in view['blocks']})
    subspan = anchor(view, CONDITION, start=7, end=len(CONDITION) - 1)
    selection['field_evidence'][field] = {'span': span(subspan), 'quote': 'bij roodheid', 'missing_reason': None}
    annotation.save(console, **scope, command_id=str(uuid4()), annotation_id=aid, expected_revision=2,
                    expected_generation=5, extraction_hash=view['extraction_hash'],
                    normalization=view['normalization'], selection=selection)
    before = history(console, sid)
    for operation in (action(console, scope, operation='replace', replacement=anchor(view, REVISED)),
                      action(console, scope, operation='unlink', source=1, targets=(1,))):
        with pytest.raises(ConsoleError, match='annotation_shared_field_invalid'):
            annotation.share(console, actor_id=actor, request=operation)
        assert history(restart_production(console), sid) == before


def test_directed_reuse_respects_all_three_questions_through_build(production_console, tmp_path):
    from src.vorming.annotation_definition_v1 import propose
    from src.vorming.source_bound_fields_v3 import FIELDS
    from tests.test_human_annotation_postgres import command

    pain = 'De huid is mogelijk pijnlijk.'
    itch = 'De huid jeukt mogelijk.'
    grade = 'Het onderzoek naar pijn en jeuk heeft een lage bewijskracht.'
    period = 'Observatieperiode is een tijdvak voor onderzoek.'
    check = 'Controlemoment is een tijdstip voor onderzoek.'
    limit = 'Uitsluitend de eerste drie dagen.'
    paragraphs = (CHECK, CONDITION, pain, itch, grade, period, check, limit)
    console, scope, view = prepare_document(production_console, tmp_path, paragraphs)
    actor, sid = scope['actor_id'], scope['snapshot_id']
    recommendation = card(view, CHECK, None, {})
    condition = dict(anchor(view, CONDITION, role='condition'), tasks=['K04'])
    recommendation['selection']['ranges'].append(condition)
    recommendation['selection']['field_evidence']['condition_span'] = {
        'span': span(condition), 'quote': CONDITION, 'missing_reason': None}
    annotation.save(console, actor_id=actor, **recommendation)
    for statement in (pain, itch, period, check):
        view = annotation.overview(console, **scope)
        core = anchor(view, statement)
        ranges = [core]
        if statement in (pain, itch):
            kind = 'factual_finding'
            fields = {k: {'span': None, 'missing_reason': 'uncertain'} for k in FIELDS}
            fields.update(type_evidence_spans={'core': True}, factual_claim_span={'core': True})
            if statement == pain:
                proof = anchor(view, grade, role='evidence', function='supported_by')
                ranges.append(dict(proof, tasks=['K10', 'K12']))
        else:
            kind = 'definition'
            fields = propose([{**span(core), 'text': statement}])['field_evidence']
            for field in fields.values():
                if part := field.get('span'):
                    field['quote'] = statement[part['start']:part['end']]
            if statement == period:
                boundary = dict(anchor(view, limit, role='condition'), tasks=['K11'])
                ranges.append(boundary)
                fields['condition_span'] = {'span': span(boundary), 'quote': limit, 'missing_reason': None}
        request = command(view, ranges=ranges, status='ready')
        request['selection'].update(object_type=kind, field_evidence=fields)
        annotation.save(console, actor_id=actor, **request)

    # A recommendation can accept K10, but never the accompanying K12. K11 is definition-only.
    before = history(console, sid)
    for source, name in [(1, 'evidence'), (3, 'condition')]:
        invalid = action(console, scope, source=source, role=name, targets=(source, 0))
        with pytest.raises(ConsoleError, match='annotation_relationship_invalid'):
            annotation.share(console, actor_id=actor, request=invalid)
    assert history(restart_production(console), sid) == before

    for source, name, targets in [(0, 'condition', (0, 1, 2)), (1, 'evidence', (1, 2)), (3, 'condition', (3, 4))]:
        request = action(console, scope, source=source, role=name, targets=targets)
        annotation.share(console, actor_id=actor, request=request)
    execute_build(restart_production(console), actor, sid)
    objects = {o['content']['clean_text']: o for o in restart_production(console).snapshot_objects(sid)
               if o.get('metadata', {}).get('human_annotation')}
    expected = {CHECK: {CONDITION: ['K04']}, pain: {CONDITION: ['K04'], grade: ['K10', 'K12']},
                itch: {CONDITION: ['K04'], grade: ['K10', 'K12']}, period: {limit: ['K11']}, check: {limit: ['K11']}}
    assert set(objects) == set(expected)
    for statement, bindings in expected.items():
        metadata = objects[statement]['metadata']
        entries = metadata['source_bound_context']['entries']
        assert len(entries) == len(bindings)
        assert {e['text']: e['tasks'] for e in entries} == bindings
        assert all(r['shared'] for r in metadata['human_annotation']['ranges'] if r['role'] != 'core')
        assert (metadata['human_annotation'].get('question') == 'factual_finding') == (statement in (pain, itch))


def test_shared_exception_overrides_only_one_confirmed_role_until_unlinked(production_console, tmp_path):
    from src.vorming import annotation_document_context_v1 as context
    from tests.test_annotation_document_context_postgres import field

    console, scope, view = prepare_document(production_console, tmp_path, (POPULATION, CHECK, RECORD, THIRD, EXCEPTION, WHY))
    actor = scope['actor_id']
    for draft in (field(view, 'population', POPULATION), dict(field(view, 'scope'), absent=True), field(view, 'exception', WHY)):
        context.save(console, actor_id=actor, request=draft)
    snapshot = context.read(console, **scope)
    context.confirm(console, actor_id=actor, request={
        'snapshot_id': scope['snapshot_id'], 'basis': snapshot['basis'], 'revisions': dict.fromkeys(context.DOCUMENT_ROLES, 1)})
    fields = context.read(console, **scope)['fields']
    for text in (CHECK, RECORD, THIRD):
        command = card(view, text, None, fields if text != CHECK else {'population': fields['population']})
        if text == CHECK:
            command['selection']['ranges'].append(dict(anchor(view, EXCEPTION, role='exception'), tasks=['K05']))
        annotation.save(console, actor_id=actor, **command)
        view = annotation.overview(console, **scope)

    before = view['entries']
    annotation.share(console, actor_id=actor, request=action(console, scope, role='exception'))
    a, b, c = annotation.overview(console, **scope)['entries']
    assert [r['quote'] for r in b['ranges'] if r['role'] == 'exception'] == [EXCEPTION]
    assert [link['role'] for link in b['document_links']] == ['population']
    assert c == before[2]
    unlink = action(console, scope, source=1, role='exception', targets=(1,), operation='unlink')
    annotation.share(console, actor_id=actor, request=unlink)
    console = restart_production(console)
    original, restored, untouched = annotation.overview(console, **scope)['entries']
    assert original == a and untouched == c
    assert role(restored, 'exception')['quote'] == WHY
    assert restored['document_links'] == before[1]['document_links']
    assert context.read(console, **scope)['fields'] == fields

    sid = scope['snapshot_id']
    execute_build(console, actor, sid)
    built = {obj['content']['clean_text']: obj['metadata'] for obj in restart_production(console).snapshot_objects(sid)
             if obj.get('metadata', {}).get('human_annotation')}
    assert set(built) == {CHECK, RECORD, THIRD}
    for statement, entry in [(CHECK, original), (RECORD, restored), (THIRD, untouched)]:
        proof = built[statement]['human_annotation']
        assert (proof['annotation_id'], proof['revision']) == (entry['annotation_id'], entry['revision'])
        bound = built[statement]['source_bound_context']['entries']
        assert len(bound) == 2 and all(item['source_mapping'] for item in bound)
        assert {item['annotation_role']: item['text'] for item in bound} == {
            'population': POPULATION, 'exception': EXCEPTION if statement == CHECK else WHY}
