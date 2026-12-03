"""#1258: Toepassing proposals keep only exact source ranges and never store anything.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
"""
import pytest

from src.operations_console_v1 import ConsoleError
from src.vorming import human_annotation_application_proposal_v1 as proposals


def _blocks():
    return [{'block_id': 'a', 'text': 'Controleer de huid dagelijks.', 'start': 0},
            {'block_id': 'b', 'text': 'Dit geldt voor patiënten in de thuiszorg en patiënten thuis.', 'start': 0},
            {'block_id': 'c', 'text': 'Alleen bij jeuk.', 'start': 0}]


def test_window_stays_in_the_focus_section():
    blocks = [dict(block_id=str(i), text='tekst', section_path=[s]) for i, s in enumerate('AABBBBA')]
    assert [b['block_id'] for b in proposals.window(blocks, '3')] == ['2', '3', '4', '5']
    with pytest.raises(ConsoleError):
        proposals.window(blocks, 'missing')


def test_window_always_keeps_a_long_focus_block():
    blocks = [dict(block_id='before', text='x' * 11000, section_path=['A']),
              dict(block_id='focus', text='y' * 13000, section_path=['A']),
              dict(block_id='after', text='z', section_path=['A'])]
    assert [b['block_id'] for b in proposals.window(blocks, 'focus')] == ['focus']
    blocks[1]['text'] = 'y' * 500
    assert [b['block_id'] for b in proposals.window(blocks, 'focus')] == ['before', 'focus', 'after']


def test_proposals_past_the_cap_count_as_dropped():
    text = ' '.join(f'regel{i:02d}' for i in range(20))
    block = [{'block_id': 'b', 'text': text, 'start': 0}]
    raw = {'proposals': [{'role': 'context', 'block_id': 'b', 'quote': f'regel{i:02d}'} for i in range(20)]}
    kept, dropped = proposals.bind(raw, block, [])
    assert len(kept) == proposals.MAX_PROPOSALS and dropped == 20 - proposals.MAX_PROPOSALS


def test_bind_keeps_exact_unique_quotes_only():
    raw = {'proposals': [
        {'role': 'population', 'block_id': 'b', 'quote': 'patiënten in de thuiszorg'},
        {'role': 'condition', 'block_id': 'c', 'quote': 'Alleen bij jeuk.'},
        {'role': 'scope', 'block_id': 'b', 'quote': 'Niet in de bron.'},          # invented
        {'role': 'population', 'block_id': 'b', 'quote': 'patiënten'},            # ambiguous
        {'role': 'context', 'block_id': 'a', 'quote': 'Controleer de huid'},      # the statement itself
        {'role': 'evidence', 'block_id': 'zz', 'quote': 'Alleen bij jeuk.'},      # unknown block
        {'role': 'actor', 'block_id': 'c', 'quote': 'jeuk'},                      # not a Toepassing row
    ]}
    taken = [{'block_id': 'a', 'start': 0, 'end': 29}]
    kept, dropped = proposals.bind(raw, _blocks(), taken)
    assert [(p['role'], p['quote']) for p in kept] == [('population', 'patiënten in de thuiszorg'),
                                                       ('condition', 'Alleen bij jeuk.')]
    assert kept[0]['block_id'] == 'b' and kept[0]['start'] == 15 and kept[0]['end'] == 40
    assert dropped == 5


def test_bind_never_proposes_overlapping_ranges_twice():
    raw = {'proposals': [{'role': 'condition', 'block_id': 'c', 'quote': 'Alleen bij jeuk.'},
                         {'role': 'exception', 'block_id': 'c', 'quote': 'bij jeuk.'}]}
    kept, dropped = proposals.bind(raw, _blocks(), [])
    assert [p['role'] for p in kept] == ['condition'] and dropped == 1


def test_bind_refuses_a_malformed_answer():
    with pytest.raises(ConsoleError):
        proposals.bind({'ranges': []}, _blocks(), [])


def test_answers_are_counts_per_row_without_text(monkeypatch):
    recorded = []
    monkeypatch.setattr('src.telemetry.hub.record_event', lambda event, **fields: recorded.append((event, fields)))
    counts = proposals.record_answers({'accepted': {'population': 1}, 'declined': {'evidence': 2}})
    assert counts['accepted']['population'] == 1 and counts['declined']['evidence'] == 2
    assert recorded[0][0] == 'annotation_application_proposal_answered'
    for bad in ({'accepted': {'quote': 1}, 'declined': {}}, {'accepted': {'population': 'x'}, 'declined': {}},
                {'accepted': {'population': 99}, 'declined': {}}, {'accepted': {}}):
        with pytest.raises(ConsoleError):
            proposals.record_answers(bad)
