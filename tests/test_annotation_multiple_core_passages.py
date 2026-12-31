"""MET-466 · One current recommendation around an independently linked condition.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: releasebewijs
"""
from src.vorming import human_annotation_v1 as annotation
from tests.production_support import restart_production
from tests.test_annotation_document_context_build import CHECK, LOCAL, RECORD, card, span
from tests.test_annotation_document_context_build import guideline as guideline
from tests.test_human_annotation_postgres import anchor
from tests.test_human_annotation_review_postgres import execute_build


def test_two_core_sentences_keep_their_own_card_and_intermediate_condition(guideline):
    console, scope, view = guideline
    request = card(view, CHECK, None, {})
    selection = request['selection']
    first, = selection['ranges']
    condition = dict(anchor(view, LOCAL, role='condition'), tasks=['K04'])
    last = anchor(view, RECORD)
    selection['ranges'].extend([last, condition])
    selection['field_evidence']['condition_span'] = {
        'span': span(condition), 'quote': LOCAL, 'missing_reason': None}
    annotation.save(console, actor_id=scope['actor_id'], **request)

    execute_build(console, scope['actor_id'], scope['snapshot_id'])
    resumed = restart_production(console)
    claim, = [obj for obj in resumed.snapshot_objects(scope['snapshot_id'])
              if obj.get('metadata', {}).get('human_annotation')]
    metadata = claim['metadata']
    assert metadata['human_annotation']['annotation_id'] == request['annotation_id']
    assert claim['content']['clean_text'] == f'{CHECK} {RECORD}'
    assert metadata['semantic_passage']['spans'] == [span(first), span(last)]
    context, = metadata['source_bound_context']['entries']
    assert context['annotation_role'] == 'condition'
    assert context['span'] == span(condition)
    assert context['text'] == LOCAL
    assert context['tasks'] == ['K04']
