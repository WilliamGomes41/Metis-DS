"""Check the #1293 verification list against the repository; no runtime proof.

The list names existing tests, the baseline inventory and the old entry
points. These checks fail when they drift apart, so the CI steps described in
its section D keep pointing at real files and the same inventory entries.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import re
from pathlib import Path

from scripts import publication_entry_inventory as inventory
from scripts.validate_change_contract import validate_change_contract

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / 'docs' / 'change-contracts'
VERIFICATION = CONTRACTS / '1293-publiceren-per-kennisobject-verification.md'
CONTRACT = CONTRACTS / '1293-publiceren-per-kennisobject.md'


def _text() -> str:
    return VERIFICATION.read_text(encoding='utf-8')


def _claims() -> dict[str, list[str]]:
    section_b = _text().split('## B.', 1)[1].split('## C.', 1)[0]
    rows = re.findall(r'^\| (V\d\d) \|(.*)\|$', section_b, re.MULTILINE)
    return {claim: [cell.strip() for cell in body.split('|')] for claim, body in rows}


def test_claims_are_numbered_consecutively_and_have_every_column():
    claims = _claims()
    assert list(claims) == [f'V{n:02d}' for n in range(1, len(claims) + 1)]
    assert all(len(cells) == 6 and all(cells) for cells in claims.values())


def test_every_acceptance_criterion_and_slice_of_the_issue_has_a_claim():
    claims = _claims().values()
    criteria = set(re.findall(r'\d', ' '.join(cells[1] for cells in claims)))
    slices = set(re.findall(r'\d', ' '.join(cells[0] for cells in claims)))
    assert {str(n) for n in range(1, 8)} <= criteria
    assert {str(n) for n in range(0, 8)} <= slices


def test_named_existing_tests_and_fixtures_exist_unless_marked_new():
    claims_and_baseline = _text().split('## C.', 1)[0]
    pattern = r'`((?:tests|scripts)/[\w/.-]+\.(?:py|html|cjs))(?:::\w+)?`( \(nieuw\))?'
    for path, new in re.findall(pattern, claims_and_baseline):
        assert new or (ROOT / path).exists(), path


def test_documented_inventory_entries_match_the_script():
    text = _text()
    for name in inventory.ENTRIES:
        assert f'`{name}`' in text, name
    documented = set(re.findall(r'--(?:retired|kept) (\w+)', text))
    assert documented <= set(inventory.ENTRIES)


def test_inventory_runs_on_the_work_tree_and_keeps_the_evidence_routes(tmp_path):
    output = tmp_path / 'inventory.json'
    assert inventory.main(['--kept', 'evidence_routes', '--output', str(output)]) == 0
    result = json.loads(output.read_text(encoding='utf-8'))
    assert set(result['entries']) == set(inventory.ENTRIES)
    assert all(entry['counts']['src'] == len(entry['callers']['src']) for entry in result['entries'].values())


def test_inventory_compare_reports_removed_and_added_callers():
    def snapshot(revision, callers):
        return {'revision': revision, 'entries': {
            name: {'counts': {'src': len(callers), 'tests': 0}, 'callers': {'src': callers, 'tests': []}}
            for name in inventory.ENTRIES}}
    diff = inventory.compare(snapshot('a', ['src/x.py:1', 'src/y.py:2']), snapshot('b', ['src/y.py:2']))
    entry = diff['entries']['diagnosis_html']['src']
    assert (entry['delta'], entry['removed'], entry['added']) == (-1, ['src/x.py:1'], [])


def test_change_contract_is_valid_and_holds_the_four_examples():
    """V01: the contract exists since slice 0 and must stay valid."""
    text = CONTRACT.read_text(encoding='utf-8')
    assert validate_change_contract(text) == []
    cited = set(re.findall(r'\bV\d\d\b', text))
    assert cited and cited <= set(_claims())
    examples = text.split('## Voorbeelden', 1)[1]
    for example in ('Eén KO', 'Selectie A en C', 'opvolger A2', 'hangen af van exact C'):
        assert example in examples, example


def test_recorded_verdicts_name_tests_that_exist():
    stand = _text().split('## E.', 1)[1]
    rows = re.findall(r'^\| (V\d\d) \| (VERIFIED|NOT VERIFIED|INCONCLUSIVE|open) \|(.*)\|$', stand, re.MULTILINE)
    assert [claim for claim, *_ in rows] == list(_claims())
    for path in re.findall(r'`(tests/[\w/.-]+\.py)', stand):
        assert (ROOT / path).exists(), path
