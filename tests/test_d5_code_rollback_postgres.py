"""D5 code rollback on the same PG authority, stale disk copies and Blob bytes.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

from tests.complete_workflow_support import complete_postgres  # noqa: F401
from tests.test_d5_pg_recovery_and_source_v1 import _scenario
from tests.test_pg_console_without_disk_mirrors import CONSOLES, MIRROR_NAMES, ROOT, _normalise
from tests.test_vsa_publish_readiness_ui_v1 import HTML_FIXTURE
from tests.test_workflow_chain_recovery_v1 import _install_schema
from src.review.review_ledger import unregister_backend

ROLLBACK = '629d63c5f2ba8781f7b2c1307e8011c6476b63e2'
COMPACT_ROLLBACK = 'cfbd9e1cec8913001ae7c26886ea4950e703d5c3'
ANNOTATION_ROLLBACK = '3da47aa158d453d103e25097676e4dcbe63f609a'


def run_previous_annotation(console, tmp_path, code, *args, document_check=False):
    checkout = tmp_path / 'previous-documentcontrole'
    checkout.mkdir()
    archive = subprocess.check_output(['git', 'archive', ANNOTATION_ROLLBACK], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(checkout, filter='data')
    bootstrap = """
import os
import sys
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalConfig
from tests.production_support import production_application

root, actor, sid, *extra = sys.argv[1:]
config = PostgresCanonicalConfig(dsn=os.environ['METIS_ROLLBACK_TEST_DSN'])
console = production_application(root, config).state.operations_kernel
scope = {'actor_id': actor, 'snapshot_id': sid}
"""
    flag = '1' if document_check else '0'
    environment = {**os.environ, 'PYTHONPATH': str(checkout),
                   'METIS_ROLLBACK_TEST_DSN': console.workflow_document_store.config.dsn,
                   'METIS_ANNOTATION_CONFIRMED_STRUCTURE': flag, 'METIS_ANNOTATION_DOCUMENT_CHECK': flag}
    execution = subprocess.run([sys.executable, '-c', bootstrap + code, str(console.root), *args],
                               cwd=checkout, env=environment, capture_output=True, text=True, timeout=45)
    assert execution.returncode == 0, execution.stderr[-3500:]


def test_previous_documentcontrole_reader_finishes_the_reserved_build(production_console, tmp_path, monkeypatch):
    from src.vorming import human_annotation_build_v1 as build
    from src.vorming.worker_handover_v1 import native_attempt
    from tests.production_support import restart_production
    from tests.test_human_annotation_build_postgres import closing, saved_source

    for setting in ('METIS_ANNOTATION_CONFIRMED_STRUCTURE', 'METIS_ANNOTATION_DOCUMENT_CHECK'):
        monkeypatch.delenv(setting, raising=False)
    console, actor, sid, _ = saved_source(production_console, tmp_path / 'runtime')
    scope = {'actor_id': actor, 'snapshot_id': sid}
    receipt = build.finalize(console, actor_id=actor, **closing(build.overview(console, **scope)))
    run_previous_annotation(console, tmp_path, """
from src.vorming import human_annotation_build_v1 as build
from src.vorming.worker_handover_v1 import native_attempt

attempt_id, seal_id = extra
view = build.overview(console, **scope)
assert view['document_round']['phase'] == 'checking'
assert view['current_build']['attempt_id'] == attempt_id
attempt = native_attempt(console, sid, attempt_id)
assert attempt['annotation_seal_id'] == seal_id
console.execute_source_selection(**scope, attempt=attempt)
""", actor, sid, receipt['attempt_id'], receipt['seal_id'], document_check=True)
    resumed = restart_production(console)
    attempt = native_attempt(resumed, sid, receipt['attempt_id'])
    assert attempt['state'] == 'succeeded' and attempt['annotation_seal_id'] == receipt['seal_id']
    assert build.overview(resumed, **scope)['already_built']
    assert not resumed.snapshot_is_published(sid)


@pytest.mark.parametrize('kind', CONSOLES)
def test_code_rollback_rebuilds_copies_and_preserves_pg_and_product_api(complete_postgres, tmp_path, monkeypatch, kind):
    root = tmp_path / 'runtime-root'
    def checkout(commit):
        path = tmp_path / commit
        path.mkdir()
        archive = subprocess.check_output(['git', 'archive', commit], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(path, filter='data')
        return path

    try:
        context, guard = _scenario(complete_postgres, root, monkeypatch, kind)
        console, accounts = context['console'], context['accounts']
        with guard.installed(monkeypatch):
            receipt = console.ingest(actor_id=accounts['researcher']['account_id'],
                filename='rollback-successor.html', data=HTML_FIXTURE.read_bytes() + b'<!-- rollback -->',
                content_type='text/html', ingest_kind='new_version',
                replaces_snapshot_id=context['successor']['snapshot_id'], title='Rollback successor',
                version='5.0', date='2026-09-16', live_url='https://example.test/d5',
                class_='richtlijn', family='d4', named_reviewers=[accounts['reviewer']['account_id']])
        before = context['adapter'].export_state()
        payload = tmp_path / 'input.json'
        payload.write_text(json.dumps(dict(root=str(root), kind=kind, accounts=accounts,
            snapshot_id=receipt['snapshot_id'],
            blobs={key: base64.b64encode(value).decode() for key, value in context['source'].blobs.items()})))
        outcomes = []
        for name, code in (('current', ROOT), ('legacy', checkout(ROLLBACK)), ('rollback', checkout(COMPACT_ROLLBACK))):
            if name != 'current':
                _install_schema(complete_postgres.dsn)  # Fixture-owned empty target only.
                context['adapter'].restore_state(before)
                runtime = root / 'runtime'
                (runtime / 'objects').mkdir(exist_ok=True)
                (runtime / 'release_manifests').mkdir(exist_ok=True)
                for file in MIRROR_NAMES:
                    (runtime / file).write_text('{"stale":true}\n')
                for row in before['workflow_tables']['documents']:
                    (runtime / 'objects' / (row['snapshot_id'] + '.jsonl')).write_text('{"stale":true}\n')
                for row in before['tables']['publication_releases']:
                    (runtime / 'release_manifests' / (row['release_id'] + '.json')).write_text('{"stale":true}\n')
            data = json.loads(payload.read_text())
            data['legacy'] = name == 'legacy'
            payload.write_text(json.dumps(data))
            output = tmp_path / f'{name}.json'
            env = {**os.environ, 'PYTHONPATH': str(code), 'TZ': 'UTC'}
            result = subprocess.run([sys.executable, str(ROOT / 'tests/d5_rollback_support.py'), str(payload), str(output)],
                                    cwd=code, env=env, capture_output=True, text=True, timeout=90)
            if name == 'legacy':
                # The pre-D5 writer owns only inline envelopes. 1/1 must reject
                # that reader before any mutation, including with stale mirrors.
                assert result.returncode != 0 and 'workflow_document_cutover_not_prepared' in result.stderr, result.stderr[-3000:]
                assert context['adapter'].export_state()['workflow_tables'] == before['workflow_tables']
                continue
            assert result.returncode == 0, result.stderr[-5000:]
            raw = json.loads(output.read_text())
            # Compare both application versions with one independent exporter.
            raw['state'] = context['adapter'].export_state()
            if name == 'rollback':
                for file in MIRROR_NAMES:
                    assert (runtime / file).read_text() == '{"stale":true}\n'

            prior_events = {row['event_id']: row for row in before['workflow_tables']['review_events']}
            actual_events = {row['event_id']: row for row in raw['state']['workflow_tables']['review_events']}
            assert prior_events.keys() <= actual_events.keys()
            for event_id, event in prior_events.items():
                assert actual_events[event_id] == event
            new_approvals = [row for event_id, row in actual_events.items()
                             if event_id not in prior_events and row['event_type'] == 'clinical_review_approve']
            assert new_approvals
            decision_evidence = {
                'assessment': {'version': 'review-assessment-v1', 'applicable': 'yes',
                               'complete': 'yes', 'placed_correctly': 'yes'},
                'supporting_evidence': {'version': 'ko-supporting-evidence-v1', 'applicability': 'not_applicable'},
            }
            for event in new_approvals:
                assert event['snapshot_id'] == receipt['snapshot_id']
                for details in (event['details'], event['event_payload']['details']):
                    assert all(details[key] == value for key, value in decision_evidence.items())
            prior_envelope = next(row['envelope_payload'] for row in before['workflow_tables']['documents']
                                  if row['snapshot_id'] == receipt['snapshot_id'])
            actual_envelope = next(row['envelope_payload'] for row in raw['state']['workflow_tables']['documents']
                                   if row['snapshot_id'] == receipt['snapshot_id'])
            assert prior_envelope.get('review_passes', {}) == {}
            assert ('review_passes' in actual_envelope) == ('review_passes' in prior_envelope)
            assert actual_envelope.get('review_passes') == prior_envelope.get('review_passes')
            outcome = _normalise(raw, root)
            existing = {e['event_id']: e for e in before['tables']['audit_events']}
            actual = {e['event_id']: e for e in raw['state']['tables']['audit_events']}
            assert {key: actual[key] for key in existing} == existing
            [publication] = [event for event in outcome['state']['tables']['audit_events']
                             if event['event_id'] not in existing and event['event_type'] == 'release_published']
            assert publication['entity_type'] == 'release'
            assert publication['details']['snapshot_id'] == receipt['snapshot_id']
            assert 'object_release' not in publication['details']
            assert publication['details']['release_scope'] == 'document'
            from src.workflows.workflow_review_postgres_v1 import PostgresWorkflowReviewStore
            previous_payloads = {r['authorization_id']: r['authorization_payload']
                                 for r in before['workflow_tables']['publish_authorizations']}
            for row in raw['state']['workflow_tables']['publish_authorizations']:
                binding_payload = row['authorization_payload']
                assert PostgresWorkflowReviewStore._binding_projection(binding_payload) == PostgresWorkflowReviewStore._binding_projection(row)
                if row['authorization_id'] in previous_payloads:
                    assert binding_payload == previous_payloads[row['authorization_id']]
                else:
                    assert all(binding_payload[key] == value for key, value in decision_evidence.items())
            formation = raw['state']['formation_recovery']
            assert formation['tables']['formation_evidence_roots']
            assert all(d['processing_storage_version'] == d['document_storage_version'] == 1
                       for d in formation['documents'])
            outcomes.append(outcome)
        assert outcomes[0] == outcomes[1]
        assert not guard.rows
    finally:
        unregister_backend(root / 'runtime/review_ledger.jsonl')
