"""A26 A04/A05 A02: actual installed routes, durable commands, deterministic barriers.

# release-control-evidence: scope/belofte opslag durable concurrent stale interrupt retry version-compat
# release-control-evidence: toegang beschikbaarheid kwaliteit metrics slop releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import asyncio
import json
from urllib.parse import urlsplit
from pathlib import Path
from threading import Event

from src.vorming import source_block_reads_v1
import pytest
from fastapi.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.vorming.pre_review_semantic_v1 import bind_pre_review_semantic_processing
from src.vorming.processing_retry_v1 import now
from tests.decision_graph_native_support import receive_tree
from tests.test_recommendation_context_v3 import response_for
from tests.semantic_fixture_support import bind_fixture_selections
from tests.complete_workflow_support import complete_postgres as workflow_postgres  # noqa: F401


@pytest.fixture(params=["postgres"])
def backend_state(request):
    # Both former labels used state() and the same production PG topology.
    # Keep native evidence IDs while running each scenario once.
    return request.param


def state(root, *, production_console):
    return production_console(root=root, processing_binder=lambda console: None)


def accounts(console):
    author = console.create_account(username='author', password='fixture-only', roles=('researcher','reviewer','publisher'))
    reviewer = console.create_account(username='reviewer', password='fixture-only', roles=('reviewer',))
    return author['account_id'], reviewer['account_id']


def bind(console, provider):
    bind_pre_review_semantic_processing(console, environ={'METIS_PASSAGE_FORMATION_MODE':'semantic-source-bound-v3',
        'METIS_LLM_API_KEY':'fixture', 'METIS_LLM_MODEL':'fixture'}, post_json=provider)


def provider(_url, _headers, payload, _timeout):
    data=json.loads(payload['input'][1]['content'])
    proposal = response_for(payload, 'Gebruik geen zalf.') if not data.get('selection_targets') else {'objects': [], 'relations': [], 'abstain_reason': 'uncertain'}
    return {'status':'completed', 'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(proposal)}]}]}


def login(client, username='author'):
    assert client.post('/login', data={'username':username, 'password':'fixture-only'}, follow_redirects=False).status_code == 303


def upload(client, reviewer, *, command='receipt', title='Fixture'):
    return client.post('/ingest', data={'ingest_kind':'new','title':title,'version':'1','date':'2026-10-08',
        'class_':'richtlijn','family':'fixture','review_mode':'single','primary_reviewer':reviewer,
        'review_option':'one_other','review_reviewers':reviewer,'command_id':command},
        files={'file':('fixture.html',b'<html><body><p>Gebruik geen zalf.</p></body></html>','text/html')},follow_redirects=False)


def start(client, console, sid, command='start'):
    return client.post('/source-selection/start',data={'document':sid,'command_id':command,
        'expected_revision':console.objects_revision(sid)},follow_redirects=False)


def drain(client, app):
    async def wait():
        await asyncio.gather(*tuple(app.state.source_selection_workers))
    client.portal.call(wait)


def _preparation_context(console):
    from src.workflows.workflow_transaction_v1 import workflow_transaction_active
    try:
        asyncio.get_running_loop()
        on_loop = True
    except RuntimeError:
        on_loop = False
    # Shared depth can belong to another request or the dispatcher scan.
    # Check whether THIS preparation thread owns the store lock.
    return on_loop, console._store_thread_lock._is_owned(), workflow_transaction_active()


def test_a26_receipt_without_provider_restart_duplicate_and_later_failure(backend_state, tmp_path, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console); author, reviewer=accounts(console); calls=[]
    def failure(*args):
        calls.append(1)
        raise ConsoleError('processing_dependency_failed')
    bind(console,failure)
    app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        login(client)
        receipt=upload(client,reviewer)
        assert receipt.status_code==303,receipt.text
        sid=console.list_envelopes()[0]['snapshot_id']
        assert receipt.headers['location']==f'/annotations?document={sid}&received=yes'
        assert calls==[]
        assert console._processing_history_envelope(sid).get('processing_attempts',[])==[]
        assert console.snapshot_objects(sid)==[]
        assert upload(client,reviewer).headers['location']==receipt.headers['location']
        assert len(console.list_envelopes())==1
        selected=client.get(receipt.headers['location'])
        assert 'Bron openen voor annotatie' in selected.text
        assert 'action="/source-selection/start"' not in selected.text
    restarted=state(tmp_path, production_console=production_console);bind(restarted,failure);app=production_app(restarted)
    before=deepcopy(restarted._envelope(sid))
    with TestClient(app,base_url='https://testserver') as client:
        login(client)
        assert start(client,restarted,sid).status_code==404
        drain(client,app)
        assert client.get('/source-selection',params={'document':sid}).status_code==200
    final=state(tmp_path, production_console=production_console)
    assert final._envelope(sid)['sha256']==before['sha256']
    assert final._verified_source_bytes(final._envelope(sid))[1].startswith(b'<html>')
    assert final._envelope(sid) == before
    assert calls == []


def test_a26_short_selection_request_health_reads_writer_refresh_duplicate(backend_state, tmp_path, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);author,reviewer=accounts(console)
    entered=Event();release=Event();calls=[];observations=[]
    bind_fixture_selections(console)
    # A tree's background work is preparing its source for annotation.
    from src.vorming import human_annotation_v1 as annotations
    original = annotations.source_record
    def paused(*args, **kwargs):
        calls.append(1)
        observations.append(_preparation_context(console))
        entered.set(); assert release.wait(5)
        return original(*args, **kwargs)
    import pytest as _pytest
    patcher = _pytest.MonkeyPatch(); patcher.setattr(annotations, 'source_record', paused)
    app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client,ThreadPoolExecutor(3) as pool:
        login(client)
        sid=receive_tree(console,author,reviewer,'Startcontrole');rev=console.objects_revision(sid)
        prepare=lambda command='start':client.post('/annotations/source',data={'document':sid,'command_id':command,
            'expected_revision':rev},follow_redirects=False)
        try:
            assert prepare().status_code==303
            assert entered.wait(3)
            progress=client.get('/source-selection',params={'document':sid})
            assert 'Fase:' in progress.text
            assert 'Verstreken:' in progress.text and 'Geschat resterend:' in progress.text
            # The selected running document is already polled: no self-link that only reloads.
            assert 'Voortgang bekijken' not in progress.text
            assert 'Updates pauzeren' in progress.text and '/source-selection/progress' in progress.text
            for path in ('/health','/source-selection','/ingest','/'):
                assert pool.submit(client.get,path).result(timeout=1).status_code==200
            assert prepare().status_code==303
            assert len(calls)==1 and len(console._processing_history_envelope(sid)['processing_attempts'])==1
            # Independent writer actually commits while provider is paused.
            assert pool.submit(console.create_account,username='independent',password='fixture-only',roles=('researcher',)).result(timeout=1)
            assert 'Status: bezig' in client.get('/source-selection',params={'document':sid}).text
        finally:release.set();drain(client,app);patcher.undo()
        # A prepared tree source opens in the annotation workplace.
        result=client.get('/source-selection',params={'document':sid})
        assert urlsplit(str(result.url)).path=='/annotations' and result.status_code==200
        assert console.processing_status(sid)['state']=='succeeded'
        assert observations==[(False,False,False)]
        assert len(calls)==1


def test_a04_a05_successor_register_then_prepare_without_lock_and_stale_parent(backend_state, tmp_path, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);author,_=accounts(console);bind_fixture_selections(console)
    policy={'contract':'explicit-review-v1','revision':1,'primary':author,'assignments':[]}
    receipt=console.ingest(actor_id=author,filename='fixture.html',data=b'<html><body><p>Een observatie is een systematische waarneming.</p></body></html>',
        content_type='text/html',ingest_kind='new',title='Fixture',version='1',date='2026-10-08',live_url='',
        class_='richtlijn',family='fixture',named_reviewers=[],review_policy=policy)
    sid=receipt['snapshot_id'];before=deepcopy(console.snapshot_objects(sid));original=console._fragments_and_spec
    entered=Event();release=Event();observations=[]
    def paused(*args,**kwargs):
        observations.append(_preparation_context(console))
        entered.set();assert release.wait(5);return original(*args,**kwargs)
    console._fragments_and_spec=paused;app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client,ThreadPoolExecutor(3) as pool:
        login(client)
        command={'document':sid,'expected_revision':console.objects_revision(sid),'command_id':'successor',
                 'reason':'Nieuwe controle','primary':author,'policy_revision':'2','new_class':'richtlijn'}
        received=client.post('/review/successor',data=command,follow_redirects=False)
        assert received.status_code==303 and received.headers['location'].startswith('/source-selection?document=')
        assert not entered.is_set()
        sid2=received.headers['location'].split('document=')[1]
        assert client.post('/review/successor',data=command,follow_redirects=False).headers['location']==received.headers['location']
        assert len(console.list_envelopes())==2
        other=client.post('/review/successor',data={**command,'command_id':'duplicate-context'},follow_redirects=False)
        assert other.status_code==400 and 'review_successor_already_exists' in other.text
        try:
            attempt, _ = console.reserve_source_selection(actor_id=author, snapshot_id=sid2, command_id='successor-start', expected_revision=console.objects_revision(sid2))
            worker = pool.submit(console.execute_source_selection, actor_id=author, snapshot_id=sid2, attempt=attempt)
            assert entered.wait(3)
            assert pool.submit(client.get,'/health').result(timeout=1).status_code==200
            assert pool.submit(client.get,'/ingest').result(timeout=1).status_code==200
            # Durable concurrent parent policy mutation must fence activation.
            with console._reprocessing_transaction(sid):
                changed=deepcopy(console._envelope(sid));changed['review_policy']['revision']=3
                console._commit_prepared_store(envelopes={sid:changed},snapshot_id=sid)
        finally:release.set()
        with pytest.raises(ConsoleError, match='snapshot_object_write_conflict'):
            worker.result(10)
    assert console.snapshot_objects(sid)==before
    assert console.snapshot_objects(sid2)==[]
    attempt=console._processing_history_envelope(sid2)['processing_attempts'][-1]
    assert attempt['state']=='failed' and attempt['error_code']=='snapshot_object_write_conflict'
    assert observations==[(False,False,False)]


def test_restart_expired_reservation_resumes_without_losing_source(backend_state, tmp_path, monkeypatch, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);author,reviewer=accounts(console)
    app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        login(client);upload(client,reviewer)
    sid=console.list_envelopes()[0]['snapshot_id']
    attempt,fresh=console.reserve_source_selection(actor_id=author,snapshot_id=sid,command_id='lost-worker',expected_revision=console.objects_revision(sid))
    assert fresh
    restarted=state(tmp_path, production_console=production_console);bind(restarted,provider)
    from datetime import datetime
    future=datetime.fromisoformat(attempt['expires_at'])+timedelta(seconds=1)
    monkeypatch.setattr('src.vorming.processing_retry_v1.now',lambda:future)
    monkeypatch.setattr('src.vorming.source_selection_v1.now',lambda:future)
    monkeypatch.setattr('src.vorming.source_processing_dispatch_v1.now',lambda:future)
    app=production_app(restarted)
    with TestClient(app,base_url='https://testserver') as client:
        login(client)
        screen=client.get('/source-selection',params={'document':sid}).text
        assert '>Hervatten</button>' not in screen
        assert start(client,restarted,sid,'resume').status_code==404
        from tests.test_review_formation_problems import execute
        execute(restarted, sid, author, 'resume')
    final=state(tmp_path, production_console=production_console)
    assert [a['state'] for a in final._processing_history_envelope(sid)['processing_attempts']]==['interrupted','succeeded']
    with pytest.raises(ConsoleError):
        final.execute_source_selection(actor_id=author,snapshot_id=sid,attempt=attempt)
    assert final.snapshot_objects(sid)


def test_layout_and_estimate_unknown(tmp_path, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);_,reviewer=accounts(console)
    with TestClient(production_app(console),base_url='https://testserver') as client:
        login(client)
        home=client.get('/').text.split('<nav class="rooms">',1)[1].split('</nav>',1)[0]
        positions=[home.index(f'title="{name}"') if f'title="{name}"' in home else home.index(f'>{name}<') for name in ('Inleveren','Vorming','Review','Publicatie','Documenten')]
        assert positions==sorted(positions)
        upload(client,reviewer)
        screen=client.get('/source-selection').text
        # #1168: a fresh received source shows the manual card with two actions.
        assert '>Annoteren</button>' in screen and 'Bekijk status bouwopdrachten' in screen
        assert '<h2>Fixture</h2>' in screen and 'Bronversie 1' in screen


def test_unauthorized_start_and_storage_failure_never_call_provider(backend_state, tmp_path, monkeypatch, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);_,reviewer=accounts(console);calls=[]
    bind(console,lambda *args:calls.append(1))
    outsider=console.create_account(username='outsider',password='fixture-only',roles=('reviewer',))
    app=production_app(console)
    with TestClient(app,base_url='https://testserver',raise_server_exceptions=False) as client:
        login(client);upload(client,reviewer)
        sid=console.list_envelopes()[0]['snapshot_id']
        login(client,'outsider')
        assert start(client,console,sid).status_code==400
        assert console._processing_history_envelope(sid).get('processing_attempts',[])==[]
        login(client)
        monkeypatch.setattr(console,'_commit_prepared_store',lambda **kwargs:(_ for _ in ()).throw(ConsoleError('workflow_document_write_failed')))
        assert upload(client,reviewer,command='broken').status_code==400
        assert len(console.list_envelopes())==1 and calls==[]


def installed_app(console):
    from tests.production_support import application_for
    return application_for(console)


@pytest.mark.parametrize('path,params',[
    ('/publish',{}),('/review',{'work':'all'}),('/review',{}),
    ('/review',{'task':'disposition'}),('/review',{'task':'contextual'}),
    ('/review',{'task':'detail'}),('/review/bronpassage',{})])
def test_a02_installed_reads_bounded_equal_and_next_request_sees_changes(backend_state, tmp_path, monkeypatch, path, params, *, production_console):
    import re
    import src.review.review_workboard_v1 as workboard
    import src.vorming.semantic_passage_v1 as semantic
    import src.vorming.source_reconstruction_v1 as reconstruction
    from src.vorming.source_accountability_v1 import is_source_record
    # Preserve the visible timestamp in the equality proof at one fixed instant.
    monkeypatch.setattr(workboard, '_observed_at', lambda: '2026-10-21T12:34:59+00:00')
    console=state(tmp_path, production_console=production_console);author,reviewer=accounts(console)
    texts=['Gebruik geen zalf.',*[f'Bronpassage {i} bevat aanvullende informatie voor menselijke beoordeling.' for i in range(30)]]
    def select(_url,_headers,payload,_timeout):
        data=json.loads(payload['input'][1]['content'])
        if not data.get('selection_targets') and any('Gebruik geen zalf.' in b['text'] for b in data['source_blocks']):
            return provider(_url,_headers,payload,_timeout)
        return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({'objects':[],'relations':[],'abstain_reason':'uncertain'})}]}]}
    bind(console,select)
    sid=console.ingest(actor_id=author,filename='fixture.html',data=('<html><body>'+''.join(f'<p>{t}</p>' for t in texts)+'</body></html>').encode(),
        content_type='text/html',ingest_kind='new',title='Fixture',version='1',date='2026-10-08',live_url='',
        class_='richtlijn',family='fixture',named_reviewers=[author,reviewer])['snapshot_id']
    rows=console.snapshot_objects(sid)
    assert sum(is_source_record(o) for o in rows)==30
    source_obj=next(o for o in rows if is_source_record(o))
    candidate=next(o for o in rows if o.get('proposed_object_type')=='recommendation')
    query={**params}
    if path!='/publish' and (params.get('task') or path=='/review/bronpassage'):
        query['document']=sid
    if params.get('task')=='detail':
        query.pop('task');query['object']=candidate['object_id']
    if path=='/review/bronpassage':query['object']=source_obj['object_id']
    original=semantic._reconstructed_blocks;calls=[];representations=[]
    def counted(rows):
        rows=list(rows)
        calls.append(1);representations.append(deepcopy(rows));return original(rows)
    monkeypatch.setattr(semantic,'_reconstructed_blocks',counted)
    # Prepared source views build their blocks through the reconstruction owner.
    monkeypatch.setattr(reconstruction, "reconstruct_source_blocks", counted)
    monkeypatch.setattr(source_block_reads_v1,'_reconstructed_blocks',counted)
    app=installed_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        login(client)
        response=client.get(path,params=query)
        assert response.status_code==200,response.text
        assert len(calls)<=2,(path,query,len(calls))
        observed=len(calls)
        read=source_block_reads_v1._read_source_blocks
        def uncached(*args,**kwargs):
            token=source_block_reads_v1._source_reconstruction.set(None)
            try:return read(*args,**kwargs)
            finally:source_block_reads_v1._source_reconstruction.reset(token)
        def normalize(text):
            return re.sub(r'(name="(?:command_id|interaction_id)" value=")[^"]+',r'\1COMMAND',text)
        monkeypatch.setattr(source_block_reads_v1,'_read_source_blocks',uncached)
        without=client.get(path,params=query)
        assert normalize(response.text)==normalize(without.text)
        monkeypatch.setattr(source_block_reads_v1,'_read_source_blocks',read)
        calls.clear()
        assert client.get(path,params=query).status_code==200
        assert len(calls)<=2
        # A changed representation is rebuilt on the next request, never held
        # in an application-wide validation/authority cache.
        fragments=console.review_source_fragments(sid)
        # Mutate a detached raw representation, never the native immutable
        # carrier now prepared during ingestion. Keep the same stale-input test.
        fragments=[deepcopy(dict(row)) for row in fragments]
        changed_fragment = fragments[-1]
        if query.get('object') == candidate['object_id']:
            # A passage read deliberately excludes unrelated source rows. Race
            # evidence used by this candidate, so the test still detects stale
            # validation inputs without requiring a document-wide detail read.
            raw_ids = {row['raw_object_id'] for row in candidate['provenance']['source_fragments']}
            changed_fragment = next(row for row in fragments if row['fragment_id'] in raw_ids)
        changed_fragment['raw_text']=changed_fragment['clean_text']='Gewijzigde bron.'
        monkeypatch.setattr(console,'review_source_fragments',lambda *args,**kwargs:deepcopy(fragments))
        calls.clear();representations.clear()
        changed=client.get(path,params=query)
        assert changed.status_code==200
        assert len(calls)<=2
        if observed:
            assert calls
            assert any('Gewijzigde bron.' in json.dumps(rows,ensure_ascii=False) for rows in representations)
        print('SOURCE_REUSE_EVIDENCE='+json.dumps({'backend':'postgres' if getattr(console,'workflow_document_store',None) else 'fixture',
            'route':path,'query':query,'source_passages':30,'first_reconstructions':observed,'changed_reconstructions':len(calls)}))
        # Permission is checked anew even when preceding read succeeded.
        login(client,'reviewer')
        if path=='/publish':assert client.get(path,params=query).status_code==403


def test_installed_layout_receipt_opens_annotation_for_uploaded_source(tmp_path, *, production_console):
    import re
    console=state(tmp_path, production_console=production_console);_,reviewer=accounts(console)
    with TestClient(installed_app(console),base_url='https://testserver') as client:
        login(client)
        assert client.get('/').url.path == '/'
        receipt=upload(client,reviewer)
        selected=client.get(receipt.headers['location'])
        sid=console.list_envelopes()[0]['snapshot_id']
        assert f'name="document" value="{sid}"' in selected.text
        assert 'Bron openen voor annotatie' in selected.text
        nav=re.search(r'<nav class="rooms">(.*?)</nav>',selected.text,re.S).group(1)
        labels=re.findall(r'<a[^>]*>(.*?)</a>',nav)
        assert labels[:6]==['Mijn werk','Inleveren','Vorming','Review','Publicatie','Documenten']


def test_estimates_require_comparable_complete_observations_and_config(tmp_path):
    from src.vorming.source_selection_v1 import estimate
    configuration={'mode':'v3','model':'fixture'}
    env={'content_kind':'html','class':'richtlijn','received_source':{'bytes':1000},'processing_configuration':configuration}
    docs=[]
    for elapsed in (120,180,240):
        docs.append({**deepcopy(env),'processing_attempts':[{'state':'succeeded','kind':'ingest',
            'started_at':'2026-10-08T12:00:00+00:00','finished_at':( __import__('datetime').datetime.fromisoformat('2026-10-08T12:00:00+00:00')+timedelta(seconds=elapsed)).isoformat()}]})
    assert estimate(env,docs[:2])['range_seconds'] is None
    assert estimate(env,docs)['sample_count']==3
    assert estimate(env,docs)['range_seconds']==[90,360]
    docs[0]['semantic_replay']={'provider_evidence':{'formation_incomplete':True}}
    assert estimate(env,docs)['range_seconds'] is None
    docs[0].pop('semantic_replay');docs[0]['processing_attempts'][0]['kind']='resume'
    assert estimate(env,docs)['range_seconds'] is None
    assert estimate({**env,'processing_configuration':{'mode':'v4'}},docs)['range_seconds'] is None


def test_http_partial_attempt_success_is_not_complete_then_resume_only_open_ranges(tmp_path, *, production_console):
    from tests.test_recoverable_formation_v1 import system
    from tests.test_recommendation_coverage_v1 import FIRST,SECOND
    console,sid,actor,reviewer,calls,mode,make,rebind=system(tmp_path, production_console=production_console)
    before=deepcopy(console.snapshot_objects(sid))
    first=next(o for o in before if o['content']['clean_text']==FIRST)
    restarted=make();rebind(restarted);app=installed_app(restarted)
    with TestClient(app,base_url='https://testserver') as client:
        assert client.post('/login',data={'username':'author','password':'strong-test-password'},follow_redirects=False).status_code==303
        screen=client.get('/source-selection',params={'document':sid}).text
        assert 'Vormingsproblemen' not in screen
        mode['broken']=False;prior_calls=len(calls)
        assert start(client,restarted,sid,'resume-http').status_code==404
        from tests.test_review_formation_problems import execute
        execute(restarted, sid, actor, 'resume-kernel')
        assert len(calls)==prior_calls+1
        data=json.loads(calls[-1]['input'][1]['content'])
        assert [b['text'] for b in data['source_blocks']]==[SECOND]
        assert next(o for o in restarted.snapshot_objects(sid) if o['object_id']==first['object_id'])==first
        assert not restarted.publication_readiness(sid)['publish_allowed']


def test_next_http_read_observes_tampered_source_and_new_review_decision(tmp_path, *, production_console):
    from tests.test_recoverable_formation_v1 import system
    from tests.test_recommendation_coverage_v1 import FIRST
    console,sid,actor,reviewer,_,mode,_,_=system(tmp_path,broken=False, production_console=production_console)
    candidate=next(o for o in console.snapshot_objects(sid) if o['content']['clean_text']==FIRST)
    app=installed_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        assert client.post('/login',data={'username':'reviewer','password':'strong-test-password'},follow_redirects=False).status_code==303
        before=client.get('/publish',params={'document':sid}).text
        source,_=console._verified_source_bytes(console._envelope(sid));original=source.read_bytes()
        try:
            source.write_bytes(b'corrupted source')
            changed=client.get('/publish',params={'document':sid}).text
            assert before!=changed  # genuine file change, no source-reader mock
        finally:source.write_bytes(original)
        assert client.get('/publish',params={'document':sid}).text==before
        console.review_object(actor_id=reviewer,snapshot_id=sid,object_id=candidate['object_id'],decision='reject',comment='Bewaar mijn besluit')
        after=client.get('/publish',params={'document':sid}).text
        assert before!=after
        assert not console.publication_readiness(sid)['publish_allowed']
        assert next(o for o in console.snapshot_objects(sid) if o['object_id']==candidate['object_id'])['governance']['validation_status']=='rejected'


def test_failed_receipt_sync_retries_same_registration(tmp_path, monkeypatch, *, production_app, production_console):
    import os
    console=state(tmp_path, production_console=production_console);_,reviewer=accounts(console)
    app=production_app(console)
    with TestClient(app,base_url='https://testserver',raise_server_exceptions=False) as client:
        login(client)
        original=os.fsync
        def fail(fd):raise OSError('fixture-sync-failure')
        monkeypatch.setattr('src.operations_console_v1.os.fsync',fail)
        response=upload(client,reviewer)
        assert response.status_code==500
        assert len(console.list_envelopes())==1
        monkeypatch.setattr('src.operations_console_v1.os.fsync',original)
        repeated=upload(client,reviewer)
        assert repeated.status_code==303 and len(console.list_envelopes())==1
        assert console.list_envelopes()[0].get('processing_attempts',[])==[]


def test_expired_first_selection_can_complete_with_only_retained_source(tmp_path, monkeypatch, *, production_app, production_console):
    console=state(tmp_path, production_console=production_console);author,reviewer=accounts(console)
    with TestClient(production_app(console),base_url='https://testserver') as client:
        login(client);upload(client,reviewer)
    sid=console.list_envelopes()[0]['snapshot_id']
    attempt,_=console.reserve_source_selection(actor_id=author,snapshot_id=sid,command_id='expired',expected_revision=console.objects_revision(sid))
    from datetime import datetime
    future=datetime.fromisoformat(attempt['expires_at'])+timedelta(seconds=1)
    monkeypatch.setattr('src.vorming.processing_retry_v1.now',lambda:future)
    monkeypatch.setattr('src.vorming.source_selection_v1.now',lambda:future)
    def abstain(*args):
        return {'output':[{'content':[{'type':'output_text','text':json.dumps({'objects':[],'relations':[],'abstain_reason':'uncertain'})}]}]}
    console = state(tmp_path, production_console=production_console)
    bind(console,abstain)
    app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        login(client)
        assert start(client,console,sid,'recover-empty').status_code==404
        from tests.test_review_formation_problems import execute
        execute(console, sid, author, 'recover-empty')
        from src.vorming.source_accountability_v1 import is_source_record
        objects = [o for o in console.snapshot_objects(sid) if o['object_type'] != 'document']
        assert len(objects) == 1 and is_source_record(objects[0])
    assert console._processing_history_envelope(sid)['processing_attempts'][-1]['state']=='succeeded'
    assert not console.publication_readiness(sid)['publish_allowed']
