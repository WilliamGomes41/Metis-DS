"""MET-308. Durable document proposals have no authority over individual cards.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import psycopg
import pytest

from src.console_error import ConsoleError
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from src.publication.publication_chain_recovery_v1 import PublicationChainRecoveryError
from src.vorming import annotation_document_context_v1 as context
from src.vorming import human_annotation_v1 as annotations
from src.workflows.workflow_chain_recovery_v1 import PostgresWorkflowRecoveryAdapter
from tests.postgres_support import database, install_schema
from tests.production_support import production_application, restart_production
from tests.test_human_annotation_postgres import anchor, command, source


def selection(view, text):
    item = anchor(view, text)
    return {key: item[key] for key in ('block_id', 'start', 'end', 'quote')}


def field(view, role, *texts, revision=0):
    return {'snapshot_id': view['snapshot_id'], 'command_id': str(uuid4()),
            'basis': {key: view[key] for key in context.BASIS}, 'role': role, 'revision': revision,
            'ranges': [selection(view, text) for text in texts]}


def test_concurrent_fields_retry_and_correction_are_independent(tmp_path, production_console):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    other = restart_production(console)
    request = field(view, 'scope', 'Alleen')
    alternative = field(view, 'scope', 'Controleer')

    def send(kernel, item):
        try:
            return context.save(kernel, actor_id=actor, request=item)
        except ConsoleError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(send, [console, other], [request, alternative]))
        assert results.count('annotation_write_conflict') == 1
        winner = 1 - results.index('annotation_write_conflict')
        original = [request, alternative][winner]
        assert results[winner] == {'revision': 1, 'ranges': [{**original['ranges'][0], 'role': 'scope'}]}
        assert list(pool.map(send, [console, other], [original, original])) == [results[winner]] * 2
        assert send(console, {**original, 'ranges': []}) == 'annotation_command_conflict'
        # Neither editing a different field nor an unrelated draft invalidates this field.
        annotations.save(console, actor_id=actor, **command(view, ranges=[anchor(view, 'Onderzoek')]))
        updates = list(pool.map(send, [console, other], [
            field(view, 'scope', revision=1), field(view, 'exception', 'Alleen')]))
    assert updates[0] == {'revision': 2, 'ranges': []}
    assert updates[1] == {'revision': 1, 'ranges': [{**selection(view, 'Alleen'), 'role': 'exception'}]}
    resumed = restart_production(console)
    assert send(resumed, original) == results[winner]
    current = context.read(resumed, actor_id=actor, snapshot_id=sid)
    assert current['fields'] == {'scope': updates[0], 'exception': updates[1],
                                  'population': {'revision': 0, 'ranges': []}}
    assert current['basis']['generation'] == 1
    assert len(annotations.overview(resumed, actor_id=actor, snapshot_id=sid)['entries']) == 1


def test_invalid_or_revoked_save_preserves_the_previous_confirmation(tmp_path, production_console, monkeypatch):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    request = field(view, 'scope', 'Alleen')
    first = context.save(console, actor_id=actor, request=request)
    next_request = field(view, 'scope', 'Controleer', revision=1)
    item = next_request['ranges'][0]
    split = item['quote'].index('👩') + 1
    for changes, error in [
            ({'basis': {**request['basis'], 'extraction_hash': 'stale'}}, 'annotation_representation_stale'),
            ({'basis': {**request['basis'], 'working_revision_id': 'other'}}, 'annotation_representation_stale'),
            ({'basis': {**request['basis'], 'objects_revision': 'old'}}, 'annotation_suggestion_stale'),
            ({'ranges': [{**item, 'quote': 'Andere inhoud'}]}, 'annotation_anchor_mismatch'),
            ({'ranges': [{**item, 'quote': item['quote'][:split], 'end': split}]}, 'annotation_grapheme_boundary_invalid'),
            ({'ranges': [item, item]}, 'annotation_range_duplicate'),
            ({'role': 'core'}, 'annotation_selection_invalid')]:
        with pytest.raises(ConsoleError, match=error):
            context.save(console, actor_id=actor, request={**next_request, **changes})

    storage = console.workflow_document_store.document_context
    append = storage.append

    def interrupt(con, record):
        append(con, record)
        raise RuntimeError('interrupted_after_insert')

    with monkeypatch.context() as patch:
        patch.setattr(storage, 'append', interrupt)
        with pytest.raises(RuntimeError, match='interrupted_after_insert'):
            context.save(console, actor_id=actor, request=next_request)
    console.workflow_identity_store.update_roles(actor, ['publisher'])
    with pytest.raises(ConsoleError, match='researcher_role_required'):
        context.read(console, actor_id=actor, snapshot_id=sid)
    for retry in (request, next_request):
        with pytest.raises(ConsoleError, match='researcher_role_required'):
            context.save(console, actor_id=actor, request=retry)
    console.workflow_identity_store.update_roles(actor, ['researcher'])
    reopened = restart_production(console)
    assert context.read(reopened, actor_id=actor, snapshot_id=sid)['fields']['scope'] == first
    with pytest.raises(psycopg.errors.RaiseException, match='annotation_history_immutable'):
        with reopened.workflow_document_store._connect() as con:
            con.execute("UPDATE workflow.annotation_document_context SET ranges='[]' WHERE snapshot_id=%s", (sid,))
    with reopened.workflow_document_store._connect() as con:
        con.execute('ALTER TABLE workflow.annotation_document_context DISABLE TRIGGER guard_document_context_insert')
    with pytest.raises(ConsoleError, match='annotation_input_storage_not_ready'):
        context.save(reopened, actor_id=actor, request=next_request)
    assert context.read(reopened, actor_id=actor, snapshot_id=sid)['fields']['scope'] == first
    with reopened.workflow_document_store._connect() as con:
        con.execute('ALTER TABLE workflow.annotation_document_context ENABLE TRIGGER guard_document_context_insert')
    assert context.save(reopened, actor_id=actor, request=next_request)['revision'] == 2


def test_recovery_keeps_original_field_version_and_rejects_lost_history(tmp_path, production_console):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    original = field(view, 'scope', 'Alleen')
    first = context.save(console, actor_id=actor, request=original)
    row = first['ranges'][0]
    card = command(view, ranges=[anchor(view, 'Controleer'), row])
    card['selection']['document_links'] = [{k: row[k] for k in ('block_id', 'start', 'end', 'role')}
                                          | {'revision': 1, 'accepted': True}]
    annotations.save(console, actor_id=actor, **card)
    context.save(console, actor_id=actor, request=field(view, 'scope', revision=1))
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config))
    archive = adapter.export_state()
    table = 'annotation_document_context'
    versions = archive['formation_recovery']['tables'][table]
    assert len(versions) == 2
    assert 'quote' not in versions[0]['ranges'][0]
    assert versions[0]['actor_id'] == actor and versions[0]['recorded_at']
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        for damage in ('lost_last', 'corrupt_receipt', 'missing_accepted_version'):
            broken = deepcopy(archive)
            history = broken['formation_recovery']['tables'][table]
            if damage == 'lost_last':
                history.pop()
            elif damage == 'corrupt_receipt':
                history[0]['request_hash'] = '0' * 64
            else:
                history.clear()
                broken['formation_recovery']['document_context_count'] = 0
            with pytest.raises(PublicationChainRecoveryError):
                target.restore_state(broken)
            target.assert_empty()
        with psycopg.connect(config.dsn) as con:
            con.execute('ALTER TABLE workflow.annotation_document_context DISABLE TRIGGER guard_document_context_history')
        with pytest.raises(PublicationChainRecoveryError):
            target.restore_state(archive)
        target.assert_empty()
        with psycopg.connect(config.dsn) as con:
            con.execute('ALTER TABLE workflow.annotation_document_context ENABLE TRIGGER guard_document_context_history')
        versions.reverse()
        target.restore_state(archive)
        resumed = production_application(console.root, config, runtime=console.runtime,
                                         source_store=console.source_store).state.operations_kernel
        assert context.save(resumed, actor_id=actor, request=original) == first
        assert context.read(resumed, actor_id=actor, snapshot_id=sid)['fields']['scope'] == {
            'revision': 2, 'ranges': []}
        entry, = annotations.overview(resumed, actor_id=actor, snapshot_id=sid)['entries']
        assert entry['document_links'] == card['selection']['document_links']
        assert entry['ranges'][1]['quote'] == row['quote']


def test_pre_context_archive_restores_without_inventing_confirmations(tmp_path, production_console):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    annotations.save(console, actor_id=actor, **command(view, ranges=[anchor(view, 'Controleer')]))
    adapter = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(console.workflow_document_store.config))
    current = adapter.export_state()
    archive = deepcopy(current)
    section = archive['formation_recovery']
    section['version'] = 8
    del section['document_context_count']
    del section['tables']['annotation_document_context']
    with database(console.workflow_document_store.config.dsn) as config:
        install_schema(config.dsn)
        target = PostgresWorkflowRecoveryAdapter(PostgresCanonicalPublicationStore(config))
        target.restore_state(archive)
        assert target.export_state()['formation_recovery'] == current['formation_recovery']
        resumed = production_application(console.root, config, runtime=console.runtime,
                                         source_store=console.source_store).state.operations_kernel
        assert context.read(resumed, actor_id=actor, snapshot_id=sid)['fields'] == {
            role: {'revision': 0, 'ranges': []} for role in ('population', 'scope', 'exception')}


def test_other_source_profile_cannot_load_or_store_guideline_fields(tmp_path, production_console):
    console, actor, reviewer, _, _, _ = source(production_console, tmp_path)
    sid = console.receive_source(
        actor_id=actor, filename='transcript.html', content_type='text/html',
        data=b'<html><body><p>Ik werk in de thuiszorg.</p></body></html>', ingest_kind='new',
        title='Testinterview', version='1', date='2026-12-17', live_url='', class_='transcript',
        family='test', named_reviewers=[reviewer['account_id']])['snapshot_id']
    view = annotations.prepare(console, actor_id=actor, snapshot_id=sid,
                               expected_revision=console.objects_revision(sid))
    with pytest.raises(ConsoleError, match='annotation_selection_invalid'):
        context.read(console, actor_id=actor, snapshot_id=sid)
    with pytest.raises(ConsoleError, match='annotation_selection_invalid'):
        context.save(console, actor_id=actor, request=field(view, 'scope', 'thuiszorg'))
    with console.workflow_document_store._connect() as con:
        assert not con.execute('SELECT 1 FROM workflow.annotation_document_context WHERE snapshot_id=%s', (sid,)).fetchall()
