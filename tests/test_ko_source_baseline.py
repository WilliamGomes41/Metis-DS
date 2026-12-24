"""Follow a synthetic recommendation across the existing publication boundary."""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from src.product_api_v1 import create_product_app
from src.vorming import human_annotation_v1 as annotation
from tests.ko_review_fixture_support import affirmative_assessment
from tests.test_annotation_document_context_build import CHECK, POPULATION, EXCLUSION, LOCAL, card, span
from tests.test_field_search_materialisation import CONSIDERATION, STUDY
from tests.test_human_annotation_postgres import anchor
from tests.test_human_annotation_review_postgres import candidate, execute_build
from tests.test_product_api_v1 import headers, paths, registry
from tests.test_vsa_publish_readiness_ui_v1 import MemorySourceStore

WHY = 'Vroege herkenning geeft de doorslag voor deze controle.'
UNRELEASED = 'Het interne concept noemt de proefregistratie als reden.'
OTHER = 'Een extra reden elders in de richtlijn is de snelle overdracht.'
CONTEXT = [
    ('K01', 'population', POPULATION, None),
    ('K04', 'condition', LOCAL, None),
    ('K05', 'exception', EXCLUSION, None),
    ('K08', 'evidence', WHY, 'explains'),
    ('K09', 'evidence', CONSIDERATION, 'explains'),
    ('K10', 'evidence', STUDY, 'supported_by'),
]


@pytest.fixture
def trace(production_console, tmp_path):
    console = production_console(root=tmp_path, immutable_source_store=MemorySourceStore())
    actor, reviewer, publisher = [
        console.create_account(username=role, password='fixture-only', roles=(role,))['account_id']
        for role in ('researcher', 'reviewer', 'publisher')]

    def prepare(filename, passages):
        body = ''.join(f'<p>{text}</p>' for text in passages)
        sid = console.receive_source(
            actor_id=actor, filename=filename, data=f'<html><body>{body}</body></html>'.encode(),
            content_type='text/html', ingest_kind='new', title=f'Synthetische richtlijn {filename}',
            version='1.0', date='2026-12-17', live_url='', class_='richtlijn', family='test',
            source_status='established', named_reviewers=[reviewer])['snapshot_id']
        return annotation.prepare(console, actor_id=actor, snapshot_id=sid,
                                  expected_revision=console.objects_revision(sid))

    view = prepare('skin.html', [CHECK, *(row[2] for row in CONTEXT), OTHER])
    sid = view['snapshot_id']
    scope = dict(actor_id=actor, snapshot_id=sid)
    request = card(view, CHECK, None, {})
    selection = request['selection']
    for task, role, text, function in CONTEXT:
        row = dict(anchor(view, text, role=role, function=function), tasks=[task])
        selection['ranges'].append(row)
        if role in ('population', 'condition'):
            field = 'target_group_span' if role == 'population' else 'condition_span'
            selection['field_evidence'][field] = dict(span=span(row), quote=text, missing_reason=None)
    annotation.save(console, actor_id=actor, **request)
    saved, = annotation.overview(console, **scope)['entries']
    execute_build(console, actor, sid)
    built = candidate(console, sid)
    oid = built['object_id']
    console.review_object(actor_id=reviewer, snapshot_id=sid, object_id=oid, decision='approve',
                          confirmed_object_type='recommendation', recommendation_direction='for',
                          recommendation_strength_level='not_stated', assessment=affirmative_assessment(),
                          evidence_not_applicable=False)
    reviewed = candidate(console, sid)
    ready = console.publication_readiness(sid)
    assert ready['publication_ready'], ready['blockers']
    draft = prepare('concept.html', [UNRELEASED])
    assert draft['source_identity']['sha256'] != view['source_identity']['sha256']
    app = create_product_app('real', paths=paths(tmp_path), tenant_registry=registry(docs=('*',)),
                             canonical_publication_store=console.canonical_publication_store,
                             immutable_source_store=console.immutable_source_store)
    with TestClient(app) as client:
        url = '/v1/knowledge/' + oid
        assert client.get(url, headers=headers()).status_code == 404
        before = client.post('/v1/retrieve', headers=headers(), json={'query': CHECK})
        assert before.status_code == 200 and before.json()['status'] == 'abstain'
        assert before.json()['results'] == []
        release = console.publish(actor_id=publisher, snapshot_id=sid)
        direct = client.get(url, headers=headers())
        assert direct.status_code == 200, direct.text
        search = client.post('/v1/retrieve', headers=headers(), json={'query': CHECK})
        assert search.status_code == 200 and search.json()['answerability'] == 'supported'
        hit, = search.json()['results']
        assert not hit['advice_weight'] and not search.json()['advice_weight']
        assert client.get(url).status_code == 401
        state = app.state.product.for_request()
        state.refresh()
        record = state.record_by_object[oid]
        active = console.canonical_publication_store.active_publication_rows()
        publication, = [row for row in active if row['knowledge_object']['object_id'] == oid]
        assert publication['snapshot_id'] == sid
        assert publication['publication']['release_id'] == release['release_id']
        assert draft['snapshot_id'] not in {row['snapshot_id'] for row in active}
        hidden = client.post('/v1/retrieve', headers=headers(), json={'query': UNRELEASED})
        assert hidden.status_code == 200 and hidden.json()['results'] == [], hidden.text
        assert hidden.json()['status'] == 'abstain'
        return dict(view=view, draft=draft, saved=saved, built=built, reviewed=reviewed,
                    published=publication['knowledge_object'], release=release, record=record,
                    direct=direct.json(), hit=hit)


LABELS = {
    'K01': 'Broncontext (target_group)', 'K04': 'Broncontext (condition)',
    'K05': 'Broncontext (exception)', 'K08': 'Verklaart de uitspraak',
    'K09': 'Verklaart de uitspraak', 'K10': 'Onderbouwt de uitspraak',
}


def entries(obj):
    return obj['metadata']['source_bound_context']['entries']


def check_lines(content):
    lines = content.splitlines()
    assert lines.count(CHECK) == 1
    for task, _, text, _ in CONTEXT:
        assert lines.count(f'{LABELS[task]}: {text}') == 1, task


# release-control-evidence: scope/belofte - compare the actual source spans through both read paths.
def test_reviewed_context_survives(trace):
    view, saved = trace['view'], trace['saved']
    source = view['source_identity']
    assert source['version'] == '1.0'
    blocks = {block['block_id']: block for block in view['blocks']}
    core, *ranges = saved['ranges']
    assert core['quote'] == CHECK and core['role'] == 'core'
    for row, (task, role, text, function) in zip(ranges, CONTEXT, strict=True):
        assert (row['tasks'], row['role'], row['quote'], row['evidence_function']) == (
            [task], role, text, function)
    reviewed = trace['reviewed']
    assert reviewed['governance']['validation_status'] == 'approved'
    assert reviewed['confirmed_object_type'] == 'recommendation'
    for stage in ('built', 'reviewed', 'published'):
        obj = trace[stage]
        assert obj['object_id'] == reviewed['object_id']
        assert obj['content']['clean_text'] == CHECK
        assert obj['provenance']['source_fragments'][0]['source_locator'] == (
            blocks[core['block_id']]['locations'][0]['locator'])
        assert obj['document_id'] == source['document_id']
        assert obj['source']['source_checksum'] == source['sha256']
        assert obj['source']['version'] == source['version']
        assert obj['metadata']['human_annotation']['annotation_id'] == saved['annotation_id']
        for row, bound in zip(ranges, entries(obj), strict=True):
            block = blocks[row['block_id']]
            assert bound['span'] == span(row)
            assert bound['text'] == row['quote'] == block['text'][row['start']:row['end']]
            assert bound['annotation_role'] == row['role']
            for key in ('tasks', 'relationship_id', 'evidence_function'):
                assert bound[key] == row[key]
            ref, = bound['source_refs']
            assert [ref['fragment_id']] == block['source_fragment_ids']
            assert ref['source_locator'] == block['locations'][0]['locator']

    record = trace['record']
    md = record['metadata']
    assert md['object_version'] == trace['published']['object_version'] == reviewed['object_version']
    assert md['document_id'] == source['document_id']
    assert md['source_version'] == source['version']
    assert md['source_bound_context'] == entries(trace['published'])
    assert md['source_locator'] == blocks[core['block_id']]['locations'][0]['locator']
    check_lines(record['retrieval_text'])
    # Structured roles and per-passage locators survive internally. The rendered
    # explanation label merges K08 and K09, while K10 retains a distinct label.
    for api in (trace['direct'], trace['hit']):
        assert api['knowledge_object_id'] == md['object_id'] == reviewed['object_id']
        assert api['document_id'] == md['document_id']
        assert api['object_version'] == md['object_version']
        assert api['release']['release_id'] == md['release_id'] == trace['release']['release_id']
        assert api['source']['version'] == source['version']
        assert api['source']['url'] == md['source_url'] == reviewed['source']['source_url']
        assert api['projection_hash'] == record['projection_hash']
        assert api['content'] == record['retrieval_text']
        assert 'source_bound_context' not in api
        assert api['target_group'] == []
    assert trace['hit']['source']['locator'] == md['source_locator']
    assert 'locator' not in trace['direct']['source']
    assert trace['hit']['except_if'] == trace['hit']['applies_if'] == []

    # release-control-evidence: slop - a result without the reviewed exception must fail.
    omitted = '\n'.join(line for line in trace['hit']['content'].splitlines() if EXCLUSION not in line)
    with pytest.raises(AssertionError, match='K05'):
        check_lines(omitted)


def first_gap(trace, text, *, source='view'):
    view = trace[source]
    block, = [b for b in view['blocks'] if b['text'] == text]
    identity = view['source_identity']
    if identity['snapshot_id'] != trace['view']['snapshot_id']:
        return 'unreleased'
    links = [row for row in trace['saved']['ranges']
             if row['block_id'] == block['block_id'] and row['quote'] == text]
    if not links:
        return 'annotation'
    link, = links

    def matches(row):
        return (row['relationship_id'] == link['relationship_id'] and row['text'] == text
                and row['tasks'] == link['tasks'] and row['span'] == span(link)
                and row['annotation_role'] == link['role']
                and row['evidence_function'] == link['evidence_function']
                and [ref['source_locator'] for ref in row['source_refs']] ==
                [location['locator'] for location in block['locations']])

    for stage in ('built', 'reviewed', 'published'):
        obj = trace[stage]
        if (obj['document_id'] != identity['document_id']
                or obj['source']['source_checksum'] != identity['sha256']
                or obj['source']['version'] != identity['version']
                or not any(map(matches, entries(obj)))):
            return stage
    record = trace['record']
    md = record['metadata']
    if (md['document_id'] != identity['document_id'] or md['source_version'] != identity['version']
            or not any(map(matches, md['source_bound_context']))):
        return 'projection metadata'
    line = f"{LABELS[link['tasks'][0]]}: {text}"
    if line not in record['retrieval_text'].splitlines():
        return 'projection'
    if any(api['document_id'] != identity['document_id'] or api['source']['version'] != identity['version']
           or line not in api['content'].splitlines() for api in (trace['hit'], trace['direct'])):
        return 'API'
    return None


# release-control-evidence: releasebewijs - localize loss before considering a source lookup.
def test_source_gap_vs_projection_loss(trace):
    assert first_gap(trace, WHY) is None
    assert first_gap(trace, STUDY) is None
    assert first_gap(trace, OTHER) == 'annotation'
    assert first_gap(trace, UNRELEASED, source='draft') == 'unreleased'
    assert OTHER not in trace['record']['retrieval_text']
    assert UNRELEASED not in trace['record']['retrieval_text']
    for api in (trace['hit'], trace['direct']):
        assert OTHER not in api['content'] and UNRELEASED not in api['content']

    # No linked text disappeared in this run. Inject loss only into a copy.
    lost = deepcopy(trace)
    lost['record']['metadata']['source_bound_context'] = [
        row for row in lost['record']['metadata']['source_bound_context'] if row['text'] != WHY]
    assert first_gap(lost, WHY) == 'projection metadata'
    lost['record']['retrieval_text'] = lost['record']['retrieval_text'].replace(CONSIDERATION, '')
    assert first_gap(lost, CONSIDERATION) == 'projection'
    assert first_gap(trace, CONSIDERATION) is None
    lost = deepcopy(trace)
    lost['hit']['content'] = lost['hit']['content'].replace(STUDY, '')
    assert first_gap(lost, STUDY) == 'API'

    wrong = deepcopy(trace)
    wrong['record']['metadata']['document_id'] = 'another-document'
    assert first_gap(wrong, WHY) == 'projection metadata'
    wrong['published']['source']['source_checksum'] = '0' * 64
    assert first_gap(wrong, WHY) == 'published'
    wrong = deepcopy(trace)
    reason, = [row for row in entries(wrong['reviewed']) if row['text'] == WHY]
    reason['annotation_role'] = 'condition'
    assert first_gap(wrong, WHY) == 'reviewed'
    reason['annotation_role'] = 'evidence'
    reason['source_refs'][0]['source_locator'] = {}
    assert first_gap(wrong, WHY) == 'reviewed'
