"""Offline audit of the recorded Nox comparison, separate from human acceptance.

# release-control-evidence: scope/belofte paired trials and shared card in test_matrix
# release-control-evidence: slop no extra Nox requests on the ordinary route in test_help_only_on_request
# release-control-evidence: releasebewijs incomplete data cannot justify approval in test_decision and test_stop
"""
import json
import re
from hashlib import sha256

import pytest

from tests.nox_pilot.decision import ROOT, PLAN, compare, decision, summary

rows = json.loads((ROOT/'final.json').read_text())


def test_matrix():
    assert sha256((ROOT/'plan.json').read_bytes()).hexdigest() == (ROOT/'plan.sha256').read_text().split()[0]
    assert len(rows) == 9
    for _, source, start, end, quote, _ in PLAN['cases']:
        assert source[start:end] == quote
    assert [(r['kind'],r['mode'],r['order']) for r in rows] == [
        (case[0],mode,i) for case in PLAN['cases'] for i,mode in enumerate(case[-1],1)]
    for case in PLAN['cases']:
        group = [r for r in rows if r['kind']==case[0]]
        assert all(r['revision']==r['writes'] for r in group)
        assert all(re.fullmatch(r'[0-9a-f]{64}', r['fingerprint']) for r in group)
        assert len({r['fingerprint'] for r in group})==1
        assert len({r['revision'] for r in group if r['mode']!='hand'})==1
        assert all(r['revision']==(3 if r['mode']=='hand' else 2) for r in group)
        assert all(compare(case,r)['correct'] for r in group)
    shared=json.loads((ROOT/'shared.json').read_text())
    assert [r['mode'] for r in shared]==['tekst','hand','spraak']
    assert all(type(r['nav_ms']) is int and r['nav_ms'] > 0 for r in shared)
    assert all(r['others_unchanged'] is True and r['condition_unchanged'] is True and
               (r['role'],r['start'],r['end'])==('exception',8,25) for r in shared)
    for mode in ('hand','tekst','spraak'):
        assert sorted(r['order'] for r in rows if r['mode']==mode)==[1,2,3]


def test_decision():
    assert PLAN['participants'] == 0 and PLAN['budget_usd'] == 0
    assert decision([])=='GEEN VRIJGAVE'
    for mode,s in summary(rows).items():
        assert s['counts']['navigation']==3 and s['counts']['correct']==3
        assert not any(s['counts'][key] for key in
                       ('missed', 'wrong', 'short', 'long', 'negation', 'uncertainty'))
        assert s['n']==s['correct_tasks']==3
        assert s['usd_per_correct']==0 and s['distraction'] is None and s['real_recognition'] is None
        assert all(x>0 for x in s['median_ms'].values())
    assert summary(rows[1:])['hand']['correct_tasks']==2
    assert summary([])['hand']['usd_per_correct'] is None
    with pytest.raises(ValueError, match='dubbele meting'):
        summary(rows + rows[:1])
    for value in (0, -1, True, None):
        with pytest.raises(ValueError, match='nav_ms'):
            summary([dict(rows[0], nav_ms=value), *rows[1:]])
    with pytest.raises(ValueError, match='korter'):
        summary([dict(rows[0], total_ms=1, select_ms=2)])


def test_stop():
    conditions=dict(reviewed=True,privacy=True,supplier=True,consent=True,matched=True,benefit=True,authorized=True)
    for event in ('lek','hoorbaar','onbevoegd','andere_kaart','ongevraagd','boomverbinding','onbedoelde_opslag','onbedoelde_microfoon'):
        assert decision([event], **conditions)=='STOP'
    assert decision([], **conditions) == 'VOORLEGGEN AAN PROJECTEIGENAAR'
    for key in conditions:
        for missing in (False, None, 'false'):
            assert decision([], **{**conditions, key: missing}) == 'GEEN VRIJGAVE'


def test_help_only_on_request():
    assert all(r['calls']==(0 if r['mode']=='hand' else 3) for r in rows)
    checks=json.loads((ROOT/'controls.json').read_text())
    assert len(set(checks)) == len(checks) == 10
    assert set(checks) == {
        'tests.test_nox_shell::test_help_only_on_request',
        'tests.test_nox_commands::test_no_model',
        'tests.test_nox_annotate::test_once',
        'tests.test_nox_annotate::test_help_only_on_request',
        'tests.test_nox_source_selection::test_isolation',
        'tests.test_nox_transcription::test_failure_does_not_echo_provider_content',
        'tests.test_guideline_selection_overview::test_read_type_specific_fields_and_shared_context',
        'tests.test_guideline_selection_overview::test_protect_bound_cards_and_read_only_access',
        'tests.test_annotation_sharing_postgres::test_share_rolls_back_after_actual_second_write_and_replays_once',
        'tests.test_annotation_sharing_postgres::test_directed_reuse_respects_all_three_questions_through_build',
    }


def test_selection_comparison():
    assert all(r['nav_match'] and r['total_ms']>=r['select_ms']>0 for r in rows)
    case=PLAN['cases'][0]
    assert compare(case,dict(rows[0], start=44))['negation']
    assert compare(case,dict(rows[0], start=29))['long']
    assert compare(case,dict(rows[0], end=51))['short']
    assert compare(case,dict(rows[0], start=None))['missed']
    assert compare(case,dict(rows[0], block_match=False))['wrong']
    assert not compare(case,dict(rows[0],nav_match=False))['navigation']
    assert compare(case,dict(rows[0],exact='false'))['wrong']
    assert compare(case,dict(rows[0],block_match='false'))['wrong']
    assert compare(PLAN['cases'][2],dict(rows[-1],end=42))['uncertainty']
