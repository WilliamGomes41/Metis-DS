"""Real HTTP/PostgreSQL app; controlled output replaces only external model I/O."""
import json
import time
from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_suggestion_v1 as suggestions
from tests.browser_human_annotation_fixture import app
from tests.test_annotation_suggestions import proposal, provider


def application_proposal(request):
    """#1258: deterministic proposals over the supplied section; one invented and one core quote are refused."""
    blocks = request['blocks']
    wanted = {'patiënten in de thuiszorg': 'population', 'Alleen bij jeuk.': 'condition',
              'Dit blijkt uit het onderzoek.': 'evidence', 'Niet in de bron.': 'scope'}
    proposals = []
    for block in blocks:
        for quote, role in wanted.items():
            if quote in block['text']:
                proposals.append({'role': role, 'block_id': block['block_id'], 'quote': quote})
    if blocks:
        proposals.append({'role': 'scope', 'block_id': blocks[0]['block_id'], 'quote': 'Niet in de bron.'})
        proposals.append({'role': 'context', 'block_id': request['core'][0]['block_id'], 'quote': request['core'][0]['quote']})
    return provider({'proposals': proposals})


def controlled_transport(url, headers, payload, limits):
    if payload['text']['format']['name'] == 'application_proposal':
        return application_proposal(json.loads(payload['input'][1]['content']))
    selected = json.loads(payload['input'][1]['content'])['selected']
    text = selected[0]['text']
    time.sleep(1)
    if 'Foutvoorbeeld' in text:
        raise ConsoleError('pre_review_llm_timeout')
    if 'diabetes' in text:
        raw = proposal(subject_span='de huid', predicate_span='vatbaarder kunnen zijn', support_span=text, type_evidence_spans=text)
        raw['fields']['supported_object'] = {'quote': None, 'missing_reason': 'not_stated'}
        raw['object_type'] = 'explanation'
        return provider(raw)
    if 'Controleer de huid' in text:
        return provider(proposal(subject_span='de huid', predicate_span='Controleer', type_evidence_spans=text))
    if 'De huid is droog' in text:
        raw = proposal(subject_span='De huid', predicate_span='is', defined_term='De huid',
                       definiens_span='droog en de huid is rood.', type_evidence_spans=text)
        raw['object_type'] = 'definition'
        return provider(raw)
    raw = proposal(subject_span='Het zorgplan', predicate_span='is', defined_term='Het zorgplan',
                   definiens_span='een overzicht van afspraken.', type_evidence_spans=text)
    raw['object_type'] = 'definition'
    return provider(raw)


# Production endpoint and binders execute unchanged, no mocked API or persistence.
import os
os.environ['METIS_LLM_API_KEY'] = 'synthetic-browser-test-key'
os.environ['METIS_LLM_MODEL'] = 'synthetic-browser-model'
suggestions.logged_post_json = controlled_transport
