"""Only the explicit, bound choice survives review and both public reads.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: toegang
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from src.product_api_v1 import create_product_app
from src.retrieval.retrieval_projection_v2 import build_projection, write_jsonl
from src.review.ko_receipt_ui_v1 import (
    SavedReviewReceipt,
    render_ko_receipt,
    review_type_label,
)
from src.review.ko_review_page_v1 import summary_rows
from src.review.review_assessment_v1 import displayed_review_descriptor
from src.vorming.human_annotation_contract_v1 import relationship_id
from src.vorming.semantic_passage_v1 import semantic_source_blocks
from tests.test_t7_creator_cut import _fragment
from tests.test_human_annotation_materialisation import canonical, inputs
from tests.test_product_api_consumer_contract_v1 import _assert_matches_openapi
from tests.test_product_api_v1 import headers, paths, registry
from tests.test_retrieval_projection_v2 import published_envelope


def finding(*, historical=False, with_evidence=True):
    fragments, choice = inputs()
    if not historical:
        choice['question'] = 'factual_finding'
        choice['annotation_ranges'][-1]['tasks'] = ['K10', 'K12', 'K13']
    if not with_evidence:
        choice['annotation_ranges'].pop()
    return canonical(fragments, choice)


def projection(obj):
    return build_projection([published_envelope(dict(obj, object_type='explanation',
                                                     confirmed_object_type='explanation'))])


def test_review_and_receipt_name_the_choice_and_every_role_on_the_same_literal():
    fragments, choice = inputs()
    choice['question'] = 'factual_finding'
    criterion, support = choice['annotation_ranges'][1:]
    criterion.update(role='context', tasks=['K06'])
    criterion['relationship_id'] = relationship_id(choice['human_annotation']['annotation_id'], criterion)
    support['tasks'] = ['K10', 'K12', 'K13']
    obj = canonical(fragments, choice)
    descriptor = displayed_review_descriptor(obj, [obj], 'richtlijn')
    assert descriptor.object_type == 'explanation'
    assert review_type_label(obj, 'Toelichting') == 'Kennisbevinding · Toelichting'
    rows = summary_rows(obj, [obj], descriptor)
    labels = 'Wetenschappelijke onderbouwing · Bewijskracht · Deskundigenoordeel'
    assert rows['Onderbouwing'] == [('Onderzoek beschrijft de bevinding.', labels, 'aangewezen bronpassage')]
    assert rows['Aanvullende context'][0][:2] == ('Alleen bij jeuk.', 'Klinische criteria')
    obj.update(object_type='explanation', confirmed_object_type='explanation')
    event = {'event_type': 'first_review_approve', 'object_version': obj['object_version']}
    receipt = render_ko_receipt(SavedReviewReceipt('snapshot', event, obj, (), obj['object_version'], 'Goedgekeurd'))
    for label in ('Kennisbevinding', labels, 'Klinische criteria', 'Onderzoek beschrijft de bevinding.'):
        assert label in receipt
    assert 'K12' not in receipt


@pytest.mark.parametrize('historical', [False, True])
def test_both_reads_keep_the_confirmed_type_and_do_not_relabel_legacy_proposals(tmp_path, historical):
    obj = finding(historical=historical)
    original = deepcopy(obj)
    records, errors = projection(obj)
    assert obj == original and not errors
    assert records[0]['retrieval_text'] == projection(finding(historical=not historical))[0][0]['retrieval_text']
    options = replace(paths(tmp_path), fixture_records=tmp_path / 'fixture.jsonl')
    write_jsonl(records, options.fixture_records)
    app = create_product_app('fixture', paths=options, tenant_registry=registry(docs=('human',)), allow_fixture=True)
    with TestClient(app) as client:
        direct = client.get('/v1/knowledge/' + obj['object_id'], headers=headers()).json()
        response = client.post('/v1/retrieve', headers=headers(), json={'query': 'Waarom is de huid droog?'}).json()
        _assert_matches_openapi(app.openapi(), '/v1/knowledge/{object_id}', direct)
        _assert_matches_openapi(app.openapi(), '/v1/retrieve', response, method='post')
        hit, = response['results']
        assert not response['advice_weight'] and not hit['advice_weight']
        for row in (direct, hit):
            assert row['object_type'] == 'explanation' and 'Alleen bij jeuk.' in row['content']
            if historical:
                assert 'factual_finding' not in row
                assert review_type_label(obj, 'Toelichting') == 'Toelichting'
                continue
            assert row['factual_finding'] == {
                'claim': 'De huid is droog.',
                'evidence': [{
                    'functions': ['scientific_evidence', 'evidence_certainty', 'expert_opinion'],
                    'text': 'Onderzoek beschrijft de bevinding.',
                    'source_locators': [{'locator_type': 'web_line_range', 'locator_value': 'lines:1-1'}],
                }],
            }
            assert row['source']['locator'] == obj['provenance']['source_fragments'][0]['source_locator']
            for internal in ('K10', 'K12', 'K13', 'relationship_id', 'annotation_id', 'payload_hash'):
                assert internal not in str(row)


@pytest.mark.parametrize('changed', ['core', 'position', 'role', 'context', 'reference'])
def test_finding_rejects_stale_binding_instead_of_serving_a_generic_explanation(changed):
    obj = finding()
    md = obj['metadata']
    if changed == 'core':
        md['source_bound_fields']['values']['factual_claim_span'] = 'De huid'
    elif changed == 'position':
        md['human_annotation']['ranges'][0]['start'] += 1
    elif changed == 'role':
        md['human_annotation']['ranges'][-1]['tasks'] = ['K12']
    elif changed == 'context':
        md['source_bound_context']['entries'][-1]['text'] = 'X' * len('Onderzoek beschrijft de bevinding.')
    else:
        md['human_annotation']['revision'] += 1
    records, errors = projection(obj)
    assert not records and errors[0]['errors'] == ['annotation_finding_invalid']
    assert 'Controleer de bronbinding' in review_type_label(obj, 'Toelichting')


def test_finding_does_not_infer_a_grade_or_survive_reclassification():
    obj = finding(with_evidence=False)
    records, errors = projection(obj)
    assert not errors
    assert records[0]['metadata']['factual_finding'] == {'claim': 'De huid is droog.', 'evidence': []}
    obj.update(object_type='explanation', confirmed_object_type='explanation')
    event = {'event_type': 'first_review_approve', 'object_version': obj['object_version']}
    receipt = render_ko_receipt(SavedReviewReceipt('snapshot', event, obj, (), obj['object_version'], 'Goedgekeurd'))
    assert receipt.count('Alleen bij jeuk.') == 1
    assert 'Geldt wanneer</strong><p>Alleen bij jeuk.</p>' in receipt
    obj.update(object_type='definition', confirmed_object_type='definition')
    records, errors = build_projection([published_envelope(obj)])
    assert not errors and 'factual_finding' not in records[0]['metadata']
    assert review_type_label(obj, 'Definitie') == 'Definitie'


@pytest.mark.parametrize('criterion_first', [True, False])
def test_same_words_at_two_positions_keep_their_own_context_label(criterion_first):
    fragments, choice = inputs()
    choice['question'] = 'factual_finding'
    criterion, support = choice['annotation_ranges'][1:]
    support['tasks'] = ['K10']
    criterion.update(role='context')
    fragments.append(_fragment('condition2', 'Alleen bij jeuk.'))
    other = dict(criterion, block_id=semantic_source_blocks(fragments)[-1]['block_id'])
    choice['annotation_ranges'].append(other)
    for anchor in (criterion, other):
        anchor['relationship_id'] = relationship_id(choice['human_annotation']['annotation_id'], anchor)
    (criterion if criterion_first else other)['tasks'] = ['K06']
    obj = canonical(fragments, choice)
    context = summary_rows(obj, [obj])['Aanvullende context']
    assert sorted((text, status) for text, status, _ in context) == [
        ('Alleen bij jeuk.', ''), ('Alleen bij jeuk.', 'Klinische criteria')]
    obj.update(object_type='explanation', confirmed_object_type='explanation')
    event = {'event_type': 'first_review_approve', 'object_version': obj['object_version']}
    receipt = render_ko_receipt(SavedReviewReceipt('snapshot', event, obj, (), obj['object_version'], 'Goedgekeurd'))
    assert receipt.count('Alleen bij jeuk.') == 2
    assert 'Klinische criteria' in receipt and 'Aanvullende context' in receipt
