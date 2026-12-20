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


# The per-process fixture records operation names only, never prompts or credentials.
_transport_calls = []


@app.get('/browser-test/suggestion-calls')
def suggestion_calls():
    return list(_transport_calls)


def controlled_transport(url, headers, payload, limits):
    name = payload['text']['format']['name']
    _transport_calls.append(name)
    if name.startswith('annotation_K'):
        rows = json.loads(payload['input'][1]['content'])['passages']
        target = {
            'annotation_K02': 'Setting: In de thuiszorg.',
            'annotation_K03': 'Situatie: Tijdens de ochtendronde.',
            'annotation_K04': 'Rationale: Doe dit alleen bij jeuk.',
            'annotation_K08': 'Rationale: Doe dit alleen bij jeuk.',
            'annotation_K09': 'Overweging: De kosten zijn laag.',
            'annotation_K10': 'Twee onderzoeken ondersteunen deze bevinding over pijn.',
            'annotation_K12': 'De bewijskracht voor pijn is laag.',
            'annotation_K13': 'Volgens de werkgroep blijft het effect op pijn onzeker.',
        }.get(name)
        numbers = [r['number'] for r in rows if r['text'] == target]
        if numbers and name == 'annotation_K09':
            return provider({'status': 'uncertain', 'numbers': []})
        return provider({'status': 'found' if numbers else 'not_found', 'numbers': numbers})
    if name == 'application_proposal':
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


# #1258: a card saved earlier with 'evidence not applicable', which the card itself no longer offers to set.
from fastapi import Request as _Request


@app.post('/browser-test/evidence-not-applicable')
async def _evidence_not_applicable(request: _Request):
    from copy import deepcopy
    from src.integrity_kernel import stable_hash
    body = await request.json()
    sid, annotation_id = body['snapshot_id'], body['annotation_id']
    console = app.state.operations_kernel
    with console.workflow_document_store._connect() as con:
        head = con.execute(
            'SELECT h.revision, v.status, v.author_id, v.payload FROM workflow.annotation_heads h '
            'JOIN workflow.annotation_versions v USING(snapshot_id,annotation_id,revision) '
            'WHERE h.snapshot_id=%s AND h.annotation_id=%s', (sid, annotation_id)).fetchone()
        payload = deepcopy(head['payload'])
        payload['evidence_not_applicable'] = True
        revision = head['revision'] + 1
        con.execute('INSERT INTO workflow.annotation_versions(snapshot_id,annotation_id,revision,status,author_id,payload,payload_hash) '
                    'VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)',
                    (sid, annotation_id, revision, head['status'], head['author_id'], json.dumps(payload), stable_hash(payload)))
        con.execute('UPDATE workflow.annotation_heads SET revision=%s WHERE snapshot_id=%s AND annotation_id=%s',
                    (revision, sid, annotation_id))
    return {'revision': revision}
