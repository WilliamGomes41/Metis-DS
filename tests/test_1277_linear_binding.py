"""Check the GitHub #1277 to Linear MET-191 binding (#1278); no runtime proof.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config' / 'linear_github_sync.v1.json'


def _bindings():
    return json.loads(CONFIG.read_text(encoding='utf-8'))['bindings']


def test_issue_1277_is_bound_to_met_191_once():
    matches = [b for b in _bindings() if b.get('github_issue') == 1277]
    assert matches == [{'github_issue': 1277, 'linear_issue': 'MET-191'}]


def test_met_191_is_bound_to_one_github_issue():
    assert [b['github_issue'] for b in _bindings() if b.get('linear_issue') == 'MET-191'] == [1277]
