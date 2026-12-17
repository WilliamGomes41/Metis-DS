"""Participation lifecycle evidence, HTTP authorization and exact review preservation.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from tests.ko_review_fixture_support import affirmative_assessment
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.operations_console_v1 import ConsoleError
from src.workflows.workflow_review_postgres_v1 import WorkflowReviewStoreError
from src.integrity_kernel import canonical_object_payload
from src.review.review_policy_v1 import object_policy, participants, missing_reviewers
from tests.test_decision_graph_chain import _console, _accounts, ingest, finish, command
from tests.decision_tree_test_support import confirmed_type


@pytest.fixture(params=['local', 'postgres'])
def setup(request, tmp_path, *, production_console):
    if request.param == 'postgres':
        from tests.decision_graph_native_support import native_state
        state, store, source = native_state(tmp_path, config=request.getfixturevalue("complete_postgres"))
    else:
        state = lambda node='default': _console(tmp_path, production_console=production_console)
        store = None
    console = state()
    accounts = _accounts(console)
    sid = ingest(console, accounts)['snapshot_id']
    finish(console, accounts, sid)
    return state, accounts, sid, store


def person(console, name='replacement', roles=('reviewer',)):
    return console.create_account(username=name, password='test-only-password', roles=roles, display_name=name)['account_id']


def change(console, accounts, sid, action, reviewer, **extra):
    return console.manage_review_participation(actor_id=extra.pop('actor_id', accounts['publisher']['account_id']),
        snapshot_id=sid, action=action, reviewer_id=reviewer, reason='Collega afwezig; werk overnemen',
        command_id=extra.pop('command_id',uuid4().hex), expected_revision=extra.pop('expected_revision',console.objects_revision(sid)), **extra)


def passages(console,sid):
    return [o for o in console.snapshot_objects(sid) if o['object_type']!='document']


def approve_all(console, accounts, sid, actor):
    for o in passages(console,sid):
        console.approve_second_review(actor_id=actor, snapshot_id=sid, object_id=o['object_id'], assessment=affirmative_assessment(), evidence_not_applicable=True)
    c=command(console,accounts,sid,uuid4().hex);c['actor_id']=actor
    console.confirm_decision_graph(**c)


def test_optional_add_preserves_exact_evidence_restart_and_publication(setup):
    state, accounts, sid, store=setup
    console=state()
    old=[canonical_object_payload(o) for o in passages(console,sid)]
    approvals=deepcopy(console.object_review_bindings(sid))
    graphs=deepcopy(console._envelope(sid)['decision_graph_reviews'])
    change(console,accounts,sid,'add_optional',accounts['reviewer']['account_id'],actor_id=accounts['researcher']['account_id'])
    console=state('restart')
    assert [canonical_object_payload(o) for o in passages(console,sid)]==old
    assert console.object_review_bindings(sid)==approvals
    assert console._envelope(sid)['decision_graph_reviews']==graphs
    result=console.consider_publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
    assert 'decision_graph_review_incomplete' not in result['blockers']
    assert 'required_policy_review_missing' not in result['blockers']
    if store:
        result=console.publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
        assert result['status']=='PASS',result
        with pytest.raises(ConsoleError,match='published_working_revision_immutable'):
            change(state('after-publish'),accounts,sid,'archive',accounts['reviewer']['account_id'])


def test_archive_required_then_replace_keeps_primary_and_demands_new_person(setup):
    state,accounts,sid,store=setup;console=state()
    secondary=accounts['reviewer']['account_id'];primary=accounts['researcher']['account_id']
    change(console,accounts,sid,'add_required',secondary)
    approve_all(console,accounts,sid,secondary)
    old=[canonical_object_payload(o) for o in passages(console,sid)]
    change(console,accounts,sid,'archive',secondary)
    console=state('restart')
    assert secondary not in console._envelope(sid)['named_reviewers']
    result=console.consider_publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
    assert 'archived_required_review_unfilled' in result['blockers']
    assert all(secondary in missing_reviewers(o,console.object_review_bindings(sid)) for o in passages(console,sid))
    with pytest.raises(ConsoleError,match='reviewer_not_named'):
        console.approve_second_review(actor_id=secondary,snapshot_id=sid,object_id=passages(console,sid)[0]['object_id'], assessment=affirmative_assessment(), evidence_not_applicable=True)
    with pytest.raises(ConsoleError,match='independent_replacement_required'):
        change(console,accounts,sid,'replace',secondary,replacement_id=primary)
    replacement=person(console)
    change(console,accounts,sid,'replace',secondary,replacement_id=replacement)
    assert [canonical_object_payload(o) for o in passages(console,sid)]==old
    assert all(missing_reviewers(o,console.object_review_bindings(sid))=={replacement} for o in passages(console,sid))
    approve_all(console,accounts,sid,replacement)
    console=state('verify')
    assert len(console._envelope(sid)['review_participation_history'])==3
    assert console._envelope(sid)['review_participation_history'][1]['retired_bindings']
    assert not any(missing_reviewers(o,console.object_review_bindings(sid)) for o in passages(console,sid))
    if store:
        result=console.publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
        assert result['status']=='PASS',result


def test_command_permissions_replay_and_no_policy_editor_bypass(setup):
    state,accounts,sid,_=setup;console=state()
    other=accounts['reviewer']['account_id'];primary=accounts['researcher']['account_id']
    with pytest.raises(ConsoleError,match='participation_publisher_required'):
        change(console,accounts,sid,'add_optional',other,actor_id=other)
    with pytest.raises(ConsoleError,match='reviewer_role_required'):
        change(console,accounts,sid,'add_optional',accounts['publisher']['account_id'])
    cmd_id=uuid4().hex;rev=console.objects_revision(sid)
    change(console,accounts,sid,'add_optional',other,command_id=cmd_id,expected_revision=rev)
    assert change(console,accounts,sid,'add_optional',other,command_id=cmd_id,expected_revision=rev)['idempotent']
    with pytest.raises(ConsoleError,match='participation_command_conflict'):
        change(console,accounts,sid,'add_required',other,command_id=cmd_id,expected_revision=rev)
    with pytest.raises(ConsoleError,match='snapshot_object_write_conflict'):
        change(console,accounts,sid,'archive',other,expected_revision=rev)
    with pytest.raises(ConsoleError,match='managed_participation_command_required'):
        console.change_review_policy(**command(console,accounts,sid,'bypass',policy=console._envelope(sid)['review_policy']))
    with pytest.raises(ConsoleError,match='primary_replacement_required'):
        change(console,accounts,sid,'archive',primary)


def test_http_all_mine_theme_readonly_and_escalation(tmp_path, *, production_app, production_console):
    console=_console(tmp_path, production_console=production_console);accounts=_accounts(console);sid=ingest(console,accounts)['snapshot_id']
    app=production_app(console)
    with TestClient(app,base_url='https://testserver') as client:
        client.post('/login',data={'username':'reviewer.bert','password':'bert-secret'})
        assert console._envelope(sid)['title'] not in client.get('/review').text
        all_work=client.get('/review?work=all');assert all_work.status_code==200
        assert console._envelope(sid)['title'] in all_work.text and 'Alleen lezen' in all_work.text
        assert console._envelope(sid)['title'] not in client.get('/review?work=all&theme=nonexistent').text
        before=deepcopy(console._envelope(sid));bindings=deepcopy(console.object_review_bindings(sid))
        assert client.get('/review/trajectory',params={'document':sid}).status_code==200
        assert client.get('/review',params={'document':sid,'task':'contextual'}).status_code==200
        assert console._envelope(sid)==before and console.object_review_bindings(sid)==bindings
        denied=client.post('/review/participants',data={'document':sid,'action':'add_optional','reviewer_id':accounts['reviewer']['account_id'],'reason':'self','command_id':'bad','expected_revision':console.objects_revision(sid)})
        assert denied.status_code>=400
        client.post('/login',data={'username':'publisher.carla','password':'carla-secret'})
        assert client.get('/review?work=all').status_code==200
        assert client.get('/review/participants',params={'document':sid}).status_code==200
        added=client.post('/review/participants',data={'document':sid,'action':'add_optional','reviewer_id':accounts['reviewer']['account_id'],'reason':'Collega ondersteunt','command_id':'good','expected_revision':console.objects_revision(sid)})
        assert added.status_code==200
        assert accounts['reviewer']['account_id'] in console._envelope(sid)['named_reviewers']


def test_primary_replacement_and_readd_do_not_resurrect_evidence(setup):
    state,accounts,sid,_=setup;console=state();primary=accounts['researcher']['account_id']
    new=person(console,roles=('reviewer','publisher'))
    change(console,accounts,sid,'replace',primary,replacement_id=new,actor_id=new)
    assert all(new in missing_reviewers(o,console.object_review_bindings(sid)) for o in passages(console,sid))
    for o in passages(console,sid):
        console.review_object(actor_id=new,snapshot_id=sid,object_id=o['object_id'],decision='approve',**confirmed_type(o), assessment=affirmative_assessment(), evidence_not_applicable=True)
    c=command(console,accounts,sid,'primary-confirm');c['actor_id']=new
    console.confirm_decision_graph(**c)
    change(console,accounts,sid,'add_required',primary)
    assert all(primary in missing_reviewers(o,console.object_review_bindings(sid)) for o in passages(console,sid))
    approve_all(console,accounts,sid,primary)
    change(console,accounts,sid,'archive',primary)
    change(console,accounts,sid,'add_required',primary)
    assert all(primary in missing_reviewers(o,console.object_review_bindings(sid)) for o in passages(console,sid))


def test_native_participation_publication_race_and_rollback(tmp_path, monkeypatch, *, complete_postgres):
    from tests.decision_graph_native_support import native_state
    state,store,_=native_state(tmp_path, config=complete_postgres);console=state('setup');accounts=_accounts(console)
    sid=ingest(console,accounts)['snapshot_id'];finish(console,accounts,sid)
    editor=state('editor');publisher=state('publisher');barrier=Barrier(2)
    rev=editor.objects_revision(sid)
    def race(i):
        barrier.wait(timeout=5)
        try:
            if i==0:
                return publisher.publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
            return change(editor,accounts,sid,'add_required',accounts['reviewer']['account_id'],expected_revision=rev)
        except ConsoleError as exc: return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        published, changed=list(pool.map(race,range(2)))
    if store.release_for_snapshot(sid):
        assert published['status']=='PASS';assert changed=='published_working_revision_immutable'
    else:
        assert published['status']=='BLOCKED';assert isinstance(changed,dict)
    # Independent new revision for rollback, regardless of which race won.
    other=ingest(state('new'),accounts)['snapshot_id']
    worker=state('rollback');before=deepcopy(worker._envelope(other));objects=deepcopy(worker.snapshot_objects(other));events=worker.workflow_review_store.read_events()
    original=worker._commit_prepared_store
    def fail(**kwargs):
        original(**kwargs);raise RuntimeError('after_writes_before_commit')
    monkeypatch.setattr(worker,'_commit_prepared_store',fail)
    with pytest.raises(RuntimeError,match='after_writes_before_commit'):
        change(worker,accounts,other,'add_optional',accounts['reviewer']['account_id'])
    restarted=state('verify')
    assert restarted._envelope(other)==before
    assert restarted.snapshot_objects(other)==objects
    assert restarted.workflow_review_store.read_events()==events


def test_native_concurrent_roster_changes_and_late_extraction(tmp_path, monkeypatch, *, complete_postgres):
    from tests.decision_graph_native_support import native_state
    state,_,_=native_state(tmp_path, config=complete_postgres);console=state('setup');accounts=_accounts(console)
    sid=ingest(console,accounts)['snapshot_id'];extra=person(console)
    workers=[state('one'),state('two')];barrier=Barrier(2);rev=console.objects_revision(sid)
    def race(i):
        barrier.wait(timeout=5)
        try:return change(workers[i],accounts,sid,'add_optional',[extra,accounts['reviewer']['account_id']][i],expected_revision=rev)
        except ConsoleError as exc:return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(race,range(2)))
    assert sum(isinstance(r,dict) for r in results)==1
    assert results.count('snapshot_object_write_conflict')==1
    # A formed tree is never re-extracted: its source changes only through the annotation.
    worker=state('extract');editor=state('edit')
    target=next(i for i in [extra,accounts['reviewer']['account_id']] if i not in editor._envelope(sid)['named_reviewers'])
    before=deepcopy(worker.snapshot_objects(sid))
    with pytest.raises(ConsoleError,match='decision_tree_annotation_required'):
        worker.reextract_unpublished(actor_id=accounts['researcher']['account_id'],snapshot_id=sid)
    assert worker.snapshot_objects(sid)==before
    change(editor,accounts,sid,'add_required',target)
    assert target in state('after')._envelope(sid)['named_reviewers']


def test_legacy_requires_explicit_publisher_and_preserves_exact_old_approvals(tmp_path, *, production_console):
    # Only a source without an explicit review policy is legacy; a decision tree always has one.
    from tests.test_v225_beslisboom_path import _ingest_richtlijn
    console=_console(tmp_path, production_console=production_console);accounts=_accounts(console)
    sid=_ingest_richtlijn(console,accounts)['snapshot_id']
    extra=person(console)
    before=[canonical_object_payload(o) for o in passages(console,sid)]
    named=console._envelope(sid)['named_reviewers']
    with pytest.raises(ConsoleError,match='legacy_participation_activation_requires_publisher'):
        change(console,accounts,sid,'add_optional',extra,actor_id=named[0])
    change(console,accounts,sid,'add_required',extra)
    assert [canonical_object_payload(o) for o in passages(console,sid)]==before
    assert set(named).issubset(set(participants(console._envelope(sid)['review_policy'])))
    assert all(object_policy(o)['review_basis'] is None for o in passages(console,sid))


def test_managed_route_correction_invalidates_evidence(setup):
    from tests.test_decision_graph_chain import complete_graph
    from tests.decision_tree_test_support import correct_by_annotation
    state,accounts,sid,_=setup;console=state()
    change(console,accounts,sid,'add_optional',accounts['reviewer']['account_id'])
    graph=complete_graph(console,sid);graph['nodes'][0]['mode']='unresolved'
    with pytest.raises(ConsoleError,match='decision_graph_annotation_correction_required'):
        console.update_decision_graph(**command(console,accounts,sid,'changed-route',graph=graph))
    def reopen_route(entries):
        entries['connections']=[]
    correct_by_annotation(console,accounts['researcher']['account_id'],sid,reopen_route)
    assert not console._envelope(sid).get('decision_graph_reviews')
    result = console.consider_publish(actor_id=accounts['publisher']['account_id'],snapshot_id=sid)
    assert any(b.startswith('decision_graph_') for b in result['blockers'])


def _participant_forms(html):
    from html.parser import HTMLParser

    class Forms(HTMLParser):
        def __init__(self):
            super().__init__(); self.forms=[]; self.current=None; self.select=None
        def handle_starttag(self, tag, attrs):
            a=dict(attrs)
            if tag=='form':
                self.current={'inputs':{},'choices':{}}; self.forms.append(self.current)
            elif self.current is not None:
                if tag=='input':
                    self.current['inputs'][a.get('name')]=a.get('value','')
                elif tag=='select':
                    self.select=a.get('name'); self.current['choices'][self.select]=[]
                elif tag=='option' and self.select:
                    self.current['choices'][self.select].append(a.get('value'))
        def handle_endtag(self, tag):
            if tag=='form': self.current=None
            if tag=='select': self.select=None
    parser=Forms();parser.feed(html)
    return [f for f in parser.forms if 'action' in f['inputs']]


def test_participant_forms_offer_only_available_allowed_choices(tmp_path, *, production_app, production_console):
    console=_console(tmp_path, production_console=production_console); accounts=_accounts(console); sid=ingest(console,accounts)['snapshot_id']
    primary=accounts['researcher']['account_id']; secondary=accounts['reviewer']['account_id']
    change(console,accounts,sid,'add_required',secondary)
    change(console,accounts,sid,'archive',secondary)
    optional=person(console,'archived.optional')
    change(console,accounts,sid,'add_optional',optional)
    change(console,accounts,sid,'archive',optional)
    available=person(console,'available')
    unavailable=[]
    for flag in ('retirement','blocked','disabled'):
        actor=person(console,flag)
        from src.workflows.account_retirement_v1 import retire_account
        with console.workflow_identity_store._connect() as connection:
            retire_account(connection, account_id=actor, actor_id=accounts['publisher']['account_id'],
                           reason='Unavailable fixture account', apply=True)
        unavailable.append(actor)
    with TestClient(production_app(console),base_url='https://testserver') as client:
        client.post('/login',data={'username':'publisher.carla','password':'carla-secret'})
        page=client.get('/review/participants',params={'document':sid})
        forms=_participant_forms(page.text)
        optional_add=next(f for f in forms if f['inputs']['action']=='add_optional')
        required_add=next(f for f in forms if f['inputs']['action']=='add_required')
        assert set(optional_add['choices']['reviewer_id'])=={optional,available}
        assert set(required_add['choices']['reviewer_id'])=={optional,available,secondary}
        assert not any(f['inputs']['action']=='archive' for f in forms)
        for f in forms:
            for ids in f['choices'].values():
                assert not set(ids)&set(unavailable+[accounts['publisher']['account_id'],primary])
            if f['inputs']['action']=='replace':
                target=f['inputs']['reviewer_id']
                assert set(f['choices']['replacement_id'])=={optional,available}-{target}
        # Crafted submissions still reach the authoritative command guard.
        before=deepcopy(console._envelope(sid))
        denied=client.post('/review/participants',data={**required_add['inputs'],'reviewer_id':primary,'reason':'already assigned'})
        assert denied.status_code==400 and 'neemt al deel' in denied.text
        assert console._envelope(sid)==before
        client.post('/login',data={'username':'researcher.anne','password':'anne-secret'})
        mine=_participant_forms(client.get('/review/participants',params={'document':sid}).text)
        assert [f['inputs']['action'] for f in mine]==['add_optional']


def test_trajectory_readable_history_navigation_and_archive_error(tmp_path, *, production_app, production_console):
    console=_console(tmp_path, production_console=production_console);accounts=_accounts(console);sid=ingest(console,accounts)['snapshot_id'];finish(console,accounts,sid)
    primary=accounts['researcher']['account_id']; secondary=accounts['reviewer']['account_id']
    change(console,accounts,sid,'add_required',secondary);approve_all(console,accounts,sid,secondary)
    change(console,accounts,sid,'archive',secondary)
    replacement=person(console,'Daan Vervanger')
    change(console,accounts,sid,'replace',secondary,replacement_id=replacement)
    before=deepcopy(console._envelope(sid));bindings=deepcopy(console.object_review_bindings(sid))
    with TestClient(production_app(console),base_url='https://testserver') as client:
        client.post('/login',data={'username':'publisher.carla','password':'carla-secret'})
        trajectory=client.get('/review/trajectory',params={'document':sid})
        assert trajectory.status_code==200
        assert '2 goedgekeurd' in trajectory.text and 'Passage 1 (versie ' in trajectory.text
        assert 'Verplichte reviewer toegevoegd' in trajectory.text and 'Deelname gearchiveerd' in trajectory.text
        assert 'Reviewer vervangen' in trajectory.text and 'Daan Vervanger' in trajectory.text
        assert 'Bert Reviewer: Goedgekeurd' in trajectory.text and 'historisch' in trajectory.text
        assert 'Terug naar reviewoverzicht' in trajectory.text
        assert 'add_required' not in trajectory.text and "{'approved'" not in trajectory.text
        assert not any(o['object_id'] in trajectory.text for o in passages(console,sid))
        manage=client.get('/review/participants',params={'document':sid})
        assert 'Terug naar traject' in manage.text
        denied=client.post('/review/participants',data={'document':sid,'action':'archive','reviewer_id':primary,
            'reason':'test','command_id':uuid4().hex,'expected_revision':console.objects_revision(sid)})
        assert denied.status_code==400
        assert 'primaire reviewer niet archiveren' in denied.text and 'Reviewer vervangen' in denied.text
        assert '/review/participants?document='+sid in denied.text
        assert 'Terug naar deelnemersbeheer' in denied.text
        assert console._envelope(sid)==before and console.object_review_bindings(sid)==bindings


def test_participant_page_has_no_submit_when_no_candidate_available(tmp_path, *, production_app, production_console):
    console=_console(tmp_path, production_console=production_console);accounts=_accounts(console);sid=ingest(console,accounts)['snapshot_id']
    change(console,accounts,sid,'add_required',accounts['reviewer']['account_id'])
    with TestClient(production_app(console),base_url='https://testserver') as client:
        client.post('/login',data={'username':'publisher.carla','password':'carla-secret'})
        page=client.get('/review/participants',params={'document':sid})
        forms=_participant_forms(page.text)
        assert [f['inputs']['action'] for f in forms]==['archive']
        assert forms[0]['choices']['reviewer_id']==[accounts['reviewer']['account_id']]
        assert 'Geen beschikbare reviewers voor deze handeling.' in page.text


@pytest.mark.pure_function
@pytest.mark.parametrize('flag', ['retirement', 'blocked', 'disabled'])
def test_participation_unavailable_flag_guard(flag):
    from types import SimpleNamespace
    from src.review.review_participation_v1 import _reviewer
    account = {'account_id': 'fixture-reviewer', 'roles': ['reviewer'], flag: True}
    subject = SimpleNamespace(_require_role=lambda actor_id, role: account)
    with pytest.raises(ConsoleError, match='reviewer_unavailable'):
        _reviewer(subject, 'fixture-reviewer')


def test_archive_uses_locked_bindings_despite_stale_projection(tmp_path, complete_postgres, monkeypatch):
    from tests.decision_graph_native_support import native_state
    state, _, _ = native_state(tmp_path, config=complete_postgres)
    writer = state("writer")
    accounts = _accounts(writer)
    sid = ingest(writer, accounts)["snapshot_id"]
    finish(writer, accounts, sid)
    publisher = state("publisher")
    stale = deepcopy(publisher._bindings)
    old_revision = publisher.objects_revision(sid)
    secondary = accounts["reviewer"]["account_id"]
    change(writer, accounts, sid, "add_required", secondary)
    approve_all(writer, accounts, sid, secondary)
    store = writer.workflow_review_store
    before = store.read_bindings([sid])[sid]
    retired = [row for row in before if row["reviewer_id"] == secondary]
    assert retired and all(row["valid"] for row in retired)
    events = store.read_events()

    failures = []

    def failed_refresh():
        failures.append(True)
        raise OSError("participation_refresh_fault")

    # Simulate a stale process projection even after the normal command reload.
    # The transaction and the PostgreSQL adapter remain real.
    reload_store = publisher._reload_store_locked

    def stale_projection():
        reload_store()
        publisher._bindings = deepcopy(stale)
        publisher._bindings_baseline = deepcopy(stale)

    with monkeypatch.context() as patch:
        patch.setattr(publisher, "_reload_store_locked", stale_projection)
        patch.setattr(publisher, "_refresh_review_runtime", failed_refresh)
        with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
            change(publisher, accounts, sid, "archive", secondary, expected_revision=old_revision)
        assert failures
        assert store.read_events() == events
        assert publisher.object_review_bindings(sid) == writer.object_review_bindings(sid)
        apply_delta = publisher.workflow_review_store.apply_review_binding_delta

        def fail_after_delta(*args):
            apply_delta(*args)
            raise WorkflowReviewStoreError("snapshot_object_write_conflict")

        revision = writer.objects_revision(sid)
        with monkeypatch.context() as fault:
            fault.setattr(publisher.workflow_review_store, "apply_review_binding_delta", fail_after_delta)
            with pytest.raises(ConsoleError, match="snapshot_object_write_conflict"):
                change(publisher, accounts, sid, "archive", secondary)
        assert writer.objects_revision(sid) == revision
        assert store.read_bindings([sid])[sid] == before
        assert store.read_events() == events
        result = change(publisher, accounts, sid, "archive", secondary)

    restarted = state("after-archive")
    expected = [dict(row, valid=False) if row["reviewer_id"] == secondary else row for row in before]
    assert store.read_bindings([sid])[sid] == expected
    assert restarted.object_review_bindings(sid) == writer.object_review_bindings(sid)
    assert secondary not in restarted._envelope(sid)["named_reviewers"]
    assert restarted._envelope(sid)["review_participation_history"][-1]["retired_bindings"] == retired
    assert change(restarted, accounts, sid, "archive", secondary, command_id=result["command_id"])["idempotent"]
    added = store.read_events()[len(events):]
    assert [event["event_type"] for event in added] == ["review_participation_changed"]
    assert added[0]["details"]["retired_bindings"] == retired
