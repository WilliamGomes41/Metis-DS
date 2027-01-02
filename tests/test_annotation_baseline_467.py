"""Vergelijk de nulmeting met de werkelijke taakdefinities en herladen bronposities.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from pathlib import Path

import pytest

from src.console_error import ConsoleError
from src.vorming import human_annotation_v1 as annotation
from src.vorming.human_annotation_contract_v1 import DOCUMENT_ROLES, STATUSES, card_tasks
from tests.production_support import restart_production
from tests.test_human_annotation_postgres import command, source


BASELINE = Path(__file__).resolve().parents[1] / 'docs/change-contracts/1833-nulmeting.md'


def rows():
    for line in BASELINE.read_text(encoding='utf-8').splitlines():
        if line.startswith('| '):
            yield [cell.strip() for cell in line.strip('|').split('|')]


def test_document_and_card_fields_match_the_supported_types():
    fields = [r for r in rows() if r[0].startswith(('K', 'D')) and r[0][1:].isdigit()]
    assert [r for r in fields if r[0].startswith('D')] == [
        [f'D{i}', label, role, '–', 'document']
        for i, (label, role) in enumerate(zip(
            ('Doelpopulatie', 'Setting', 'Algemene uitsluitingen'), DOCUMENT_ROLES, strict=True
        ), 1)
    ]
    kinds = ('recommendation', 'definition', 'factual_finding')
    cards = [r for r in fields if r[0].startswith('K')]
    assert [r[0] for r in cards] == [f'K{i:02}' for i in range(1, 14)]
    for code, label, role, function, supported in cards:
        assert supported.split(', ') == [k for k in kinds if code in card_tasks(k)]
        for kind in supported.split(', '):
            task = card_tasks(kind)[code]
            assert (label, role, function) == (task['label'], task['role'], task.get('evidence_function', '–'))


RECOVERY = [
    ('Technisch beheer', 'Open herstelactie'),
    ('Technisch beheer', 'Behandelaar'),
    ('Onderzoeker', 'Open actuele Documentcontrole'),
]


def compare(actions, expected, observed, status, marked_ready):
    differences = []
    if actions != RECOVERY:
        missing = [action for role, action in RECOVERY if (role, action) not in actions]
        differences.append('herstelactie ontbreekt: ' + ', '.join(missing) if missing
                           else 'herstelvolgorde of aantal gewijzigd')
    if observed != expected:
        differences.append('bronpositie of volgorde gewijzigd')
    if status not in STATUSES or marked_ready != (status == 'ready'):
        differences.append('onbekende of onjuist beoordeelde kaartstatus')
    return differences


def test_recovery_source_and_status_faults_are_distinguishable(tmp_path, production_console):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    copies = [b for b in view['blocks'] if b['text'] == 'Herhaalde paragraaf.']
    assert len(copies) == 2 and copies[0]['block_id'] != copies[1]['block_id']
    ranges = [dict(block_id=b['block_id'], start=0, end=len(b['text']), quote=b['text'],
                   role='core', evidence_function=None) for b in copies]

    def positions(items):
        return [(r['block_id'], r['start'], r['end'], r['quote'], r['role']) for r in items]

    expected = positions(ranges)
    request = command(view, ranges=ranges)
    annotation.save(console, actor_id=actor, **request)
    resumed = restart_production(console)
    state = annotation.overview(resumed, actor_id=actor, snapshot_id=sid)
    saved, = state['entries']
    assert saved['annotation_id'] == request['annotation_id'] and saved['status'] == 'draft'
    actual = positions(saved['ranges'])
    actions = [(r[1], r[2]) for r in rows() if r[0] == 'Herstel']
    assert compare(actions, expected, actual, saved['status'], False) == []
    partial = actions.copy()
    partial.remove(('Technisch beheer', 'Behandelaar'))
    assert compare(partial, expected, actual, 'draft', False) == ['herstelactie ontbreekt: Behandelaar']
    assert compare(actions, expected, actual[::-1], 'draft', False) == ['bronpositie of volgorde gewijzigd']
    assert compare(actions, expected, actual, 'unknown', True) == [
        'onbekende of onjuist beoordeelde kaartstatus']
    assert compare(actions, expected, actual, 'ready', True) == []
    assert compare(actions, expected, actual, 'draft', True) == [
        'onbekende of onjuist beoordeelde kaartstatus']
    with pytest.raises(ConsoleError, match='annotation_selection_invalid'):
        annotation.save(resumed, actor_id=actor, **command(state, ranges=ranges, status='unknown'))
    after = annotation.overview(resumed, actor_id=actor, snapshot_id=sid)
    assert after['generation'] == state['generation']
    assert after['entries'] == state['entries']
