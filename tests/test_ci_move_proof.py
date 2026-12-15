"""Regression cases for required move evidence.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest
import yaml
from pathlib import Path

from scripts import ci_move_proof as proof


FILE = 'tests/test_user.py'
CASE = FILE + '::test_access'
TESTS = {FILE: 'from src.old import access'}
MOVE = {'src/old.py': ('def access(): pass', ''),
        'src/new.py': ('', 'def access(): pass')}


def test_move_selects_existing_consumer_even_when_no_test_changed():
    assert proof.selection(MOVE, TESTS) == {FILE}


def test_added_import_without_consumers_requires_regression():
    change = {'src/new.py': ('', 'import json')}
    with pytest.raises(ValueError, match='No test'):
        proof.selection(change, TESTS)
    assert proof.selection({**change, FILE: ('', TESTS[FILE])}, TESTS) == {FILE}


def test_outside_scope_does_not_require_a_selection():
    assert proof.selection({}, {}) == set()
    assert proof.selection({'src/a.py': ('n=1', 'n=2')}, TESTS) == set()


@pytest.mark.parametrize('status', [{}, {CASE: 'skipped'}, {CASE: 'failed'},
                                    {CASE: 'passed', CASE + '2': 'skipped'}])
def test_one_missing_skipped_or_failed_selection_blocks(status):
    with pytest.raises(ValueError):
        proof.verify({FILE}, status, [])


def test_only_the_same_browser_case_can_complete_a_skip():
    browser = [['tests.test_user', 'test_access']]
    proof.verify({FILE}, {CASE: 'skipped'}, browser)
    proof.verify({FILE}, {CASE: 'passed'}, [])
    with pytest.raises(ValueError):
        proof.verify({FILE}, {CASE+'2': 'skipped'}, browser)
    with pytest.raises(ValueError):
        proof.verify({FILE}, {CASE: 'failed'}, browser)


@pytest.mark.parametrize('parents,tree', [('other head', 'same'), ('base other', 'same'),
                                         ('base head', 'different')])
def test_reject_foreign_parent_or_different_tree(monkeypatch, parents, tree):
    monkeypatch.setattr(proof, 'git', lambda *args: parents if '%P' in args[-2] else tree if args[-1]=='HEAD^{tree}' else 'same')
    with pytest.raises(ValueError):
        proof.check_revision('base', 'head')


def test_mandatory_aggregate_runs_check_for_pull_requests():
    jobs = yaml.safe_load(Path('.github/workflows/ci.yml').read_text())['jobs']
    step, = [s for s in jobs['test']['steps'] if ' -m scripts.ci_move_proof' in s.get('run', '')]
    assert step['if'] == "github.event_name == 'pull_request'"
    assert not step.get('continue-on-error')
    assert step['env']['HEAD_SHA'] == '${{ github.event.pull_request.head.sha }}'
    assert step['env']['BASE_SHA'] == '${{ github.event.pull_request.base.sha }}'


def test_real_merge_requires_report_for_tested_revision(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.chdir(tmp_path)
    def git(*args):
        return subprocess.check_output(['git', '-c', 'user.email=test@example.test',
                                        '-c', 'user.name=CI', *args], text=True).strip()

    git('init', '-b', 'main')
    Path('tests').mkdir()
    Path(FILE).write_text('def test_access(): pass')
    git('add', '.')
    git('commit', '-m', 'base')
    base = git('rev-parse', 'HEAD')
    git('switch', '-c', 'topic')
    Path(FILE).write_text('import json\ndef test_access(): pass')
    git('commit', '-am', 'import')
    head = git('rev-parse', 'HEAD')
    git('switch', 'main')
    git('merge', '--no-ff', 'topic', '-m', 'merge')
    with pytest.raises(FileNotFoundError, match='suite.json'):
        proof.main(base, head, Path('suite.json'))
    with pytest.raises(ValueError, match='exact PR'):
        proof.main(head, base, Path('suite.json'))


@pytest.mark.parametrize('before,after', [
    ('import a; import b', 'import b; import a'),
    ('if ready:\n import a', 'import a'),
    ('if ready:\n import a', 'if other:\n import a'),
    ('if ready:\n import a', 'if ready:\n pass\nelse:\n import a'),
])
def test_changed_import_execution_requires_proof(before, after):
    with pytest.raises(ValueError, match='No test'):
        proof.selection({'src/a.py': (before, after)}, TESTS)
