"""PR evidence must cover the old test IDs, not just the current collection.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import subprocess
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from scripts.ci_test_shards import collection_digest
from scripts import compare_suite
from scripts.compare_suite import compare, read_suite


def report(tmp_path):
    node = 'tests/test_demo.py::test_case[::1]'
    xs = [node]
    data = dict(commit='a'*40, python='3.13.5', postgres_version=160016,
                collected=1, tests=1, collection_digest=collection_digest(xs),
                skipped=0, errors=0, failures=0, exit_code=0, postgres_skips=[],
                shards=[dict(shard_index=0, shard_count=1, selected=xs, finished=xs,
                             commit='a'*40, exit_code=0, collection_digest=collection_digest(xs))])
    path = tmp_path / 'result.json'
    path.write_text(json.dumps(data))
    xml = ET.Element('testsuite')
    ET.SubElement(xml, 'testcase', classname='tests.test_demo', name='test_case[::1]')
    ET.ElementTree(xml).write(path.with_suffix('.xml'))
    return path


def test_read_real_parameter_name(tmp_path):
    suite = read_suite(report(tmp_path), 'a'*40, count=1)
    assert suite.status == {'tests/test_demo.py::test_case[::1]': 'passed'}


@pytest.mark.parametrize('bad', ['sha', 'missing', 'wrong_id', 'unfinished', 'skip', 'group'])
def test_reject_unusable_evidence(tmp_path, bad):
    path = report(tmp_path)
    data = json.loads(path.read_text())
    if bad == 'sha':
        data['commit'] = 'b'*40
    if bad == 'missing':
        path.with_suffix('.xml').unlink()
    if bad == 'wrong_id':
        path.with_suffix('.xml').write_text('<testsuite><testcase name="other"/></testsuite>')
    if bad == 'unfinished':
        data['shards'][0]['finished'] = []
    if bad == 'skip':
        data['skipped'] = 1
    if bad == 'group':
        data['shards'] = []
    path.write_text(json.dumps(data))
    with pytest.raises((ValueError, FileNotFoundError)):
        read_suite(path, 'a'*40, count=1)


def test_reports_losses_separately_and_accepts_additions():
    before = {'removed': 'passed', 'filtered': 'passed', 'skip': 'passed', 'old': 'skipped'}
    after = {'skip': 'skipped', 'old': 'skipped', 'new': 'passed'}
    assert compare(before, after, {'filtered'}, {}) == {
        'missing': ['removed'], 'excluded': ['filtered'], 'new_skips': ['skip']}
    assert not any(compare(before, dict(before, extra='passed'), set(), {}).values())


def test_rename_cannot_hide_a_lost_test():
    assert not any(compare({'a':'passed'}, {'b':'passed'}, set(), {'a':'b'}).values())
    for bad in ({'a':'b', 'c':'b'}, {'a':'c'}, {'z':'b'}):
        with pytest.raises(ValueError):
            compare({'a':'passed','c':'passed'}, {'b':'passed'}, set(), bad)


# Preserve existing collection IDs for suite comparison.
@pytest.mark.parametrize('target', ['inspection', 'product-api'], ids=['Dockerfile', 'Dockerfile.product-api'])
def test_lock_inputs_are_present_at_install_time(target, tmp_path):
    # Stage only COPY inputs visible at the first pip install of requirements.lock.
    root = Path(__file__).resolve().parents[1]
    recipe = (root/'deployment/docker/Dockerfile').read_text()
    assert f'FROM service-base AS {target}' in recipe.splitlines()
    for line in recipe.split('\nFROM ', 1)[0].splitlines():
        if line.startswith('COPY '):
            for src in line.split()[1:-1]:
                if (root/src).is_file():
                    (tmp_path/Path(src).name).write_bytes((root/src).read_bytes())
        if '-r requirements.lock' in line:
            assert '-r requirements-retrieval.txt' in line.split('#', 1)[0]
            assert (tmp_path/'requirements-retrieval.txt').read_bytes() == (
                root/'dependencies/requirements-retrieval.txt').read_bytes()
            break
    else:
        pytest.fail('lock installation missing')
    assert (tmp_path/'requirements.lock').exists()
    for line in (tmp_path/'requirements.lock').read_text().splitlines():
        if line.startswith('-r '):
            assert (tmp_path/line[3:]).is_file()


def test_real_filter_recorded_before_sharding(tmp_path):
    (tmp_path/'pytest.ini').write_text('[pytest]\n')
    (tmp_path/'test_demo.py').write_text('def test_keep(): pass\ndef test_drop(): pass\n')
    path = tmp_path/'ids.json'
    subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'scripts.ci_test_shards',
        '-c', str(tmp_path/'pytest.ini'), '--confcutdir', str(tmp_path), str(tmp_path),
        '-k', 'keep', '--metis-shard-index', '0', '--metis-shard-count', '1',
        '--metis-shard-manifest', str(path)], cwd=Path(__file__).resolve().parents[1],
        check=True, timeout=30)
    data = json.loads(path.read_text())
    assert data['selected'] == data['finished'] == ['test_demo.py::test_keep']
    assert data['excluded'] == ['test_demo.py::test_drop']


def test_rename_requires_preserved_assertion(monkeypatch):
    old, new = 'tests/test_demo.py::test_old', 'tests/test_demo.py::test_new'
    source = {'base': 'def test_old(): assert ok()', 'head': 'def test_new(): assert ok()'}

    def history(command, *args):
        if command == 'log':
            return f'Test-rename: {old} -> {new}'
        return source[args[0].split(':')[0]]

    monkeypatch.setattr(compare_suite, 'git', history)
    assert compare_suite.verified_renames('base', 'head') == {old: new}
    source['head'] = 'def test_new(): assert True'
    with pytest.raises(ValueError, match='Unproven'):
        compare_suite.verified_renames('base', 'head')


OLD = 'tests/test_demo.py::test_old[legacy]'
GUARD = 'tests/test_demo.py::test_reject_old'
CLAIM = 'config/test-retire/MET-123.json'
ROW = dict(test=OLD, removed='src/demo.py::Writer.inline', guard=GUARD,
           reason='The inline writer was removed. The guard checks rejection before any write.')


@pytest.fixture
def retirement(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def commit():
        subprocess.run(['git', 'add', '-A'], check=True)
        subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '-qm', 'sample'], check=True)
        return compare_suite.git('rev-parse', 'HEAD').strip()

    subprocess.run(['git', 'init', '-q'], check=True)
    Path('src').mkdir()
    source = Path('src/demo.py')
    reader = 'class Reader:\n    def inline(self): return self.read()\n'
    twin = 'class Twin:\n    def inline(self): return self.write_old()\n'
    source.write_text(twin + reader + 'class Writer:\n    def inline(self): return self.write_old()\n')
    base = commit()
    source.write_text(twin + reader + 'class Writer: pass\n')
    Path(CLAIM).parent.mkdir(parents=True)
    Path(CLAIM).write_text(json.dumps([ROW]))
    head = commit()

    def evaluate(*, start=base, end=head, before=None, after=None, excluded=(), local=False):
        return compare_suite.assess(start, end, {OLD: 'passed'} if before is None else before,
                                    {GUARD: 'passed'} if after is None else after, set(excluded), local=local)
    return evaluate, commit


def test_retirement_evidence(retirement):
    evaluate, _ = retirement
    losses, evidence, _ = evaluate()
    assert not any(losses.values())
    assert evidence == [ROW]


def test_retirement_invalid(retirement):
    evaluate, commit = retirement
    for data in ([ROW, ROW], [dict(ROW, reason='')], [dict(ROW, test='typo')],
                 [dict(ROW, removed='src/demo.py::Writer.typo')], [dict(ROW, extra=True)], []):
        Path(CLAIM).write_text(json.dumps(data))
        with pytest.raises(ValueError):
            evaluate(end=commit())
    Path(CLAIM).write_text(json.dumps([ROW]))
    Path('src/demo.py').write_text('class Writer: pass\nif True:\n    Writer.inline = replacement\n')
    with pytest.raises(ValueError):
        evaluate(end=commit())
    for body in ('if True:\n        def inline(self): return 3', 'inline = lambda self: 3'):
        Path('src/demo.py').write_text('class Writer:\n    ' + body + '\n')
        with pytest.raises(ValueError):
            evaluate(end=commit())
    Path('src/demo.py').write_text(
        'class Twin:\n    def inline(self): return self.write_old()\n'
        'class Moved:\n    def inline(self): return self.write_old()\n')
    with pytest.raises(ValueError):
        evaluate(end=commit())
    Path('src/demo.py').write_text('class Writer:\n    def renamed(self): return self.write_old()\n')
    with pytest.raises(ValueError):
        evaluate(end=commit())
    Path('src/demo.py').write_text('class Writer:\n    def inline(self): return 2\n')
    restored = commit()
    with pytest.raises(ValueError):
        evaluate(end=restored)
    Path(CLAIM).write_text(json.dumps([dict(ROW, reason='Changed after acceptance')]))
    with pytest.raises(ValueError):
        evaluate(start=restored, end=commit())


def test_retirement_losses(retirement):
    evaluate, _ = retirement
    for after in ({}, {GUARD: 'skipped'}, {GUARD: 'collected'}, {GUARD: 'passed', OLD: 'passed'}):
        with pytest.raises(ValueError):
            evaluate(after=after)
    with pytest.raises(ValueError):
        evaluate(excluded=[OLD])
    losses, _, _ = evaluate(before={OLD: 'passed', 'other': 'passed'}, after={GUARD: 'passed', 'x': 'skipped'})
    assert losses == dict(missing=['other'], excluded=[], new_skips=['x'])


def test_retirement_local(retirement, monkeypatch):
    from scripts import agent_proof
    evaluate, _ = retirement
    called = []
    monkeypatch.setattr(agent_proof, 'verify_mapped', lambda tests: called.extend(tests.values()))
    assert evaluate(local=True, after={GUARD: 'collected'}) == evaluate()
    assert called == [GUARD]

    def fail(tests):
        raise ValueError('guard failed')
    monkeypatch.setattr(agent_proof, 'verify_mapped', fail)
    with pytest.raises(ValueError, match='guard failed'):
        evaluate(local=True, after={GUARD: 'collected'})


def test_retirement_review():
    from scripts import agent_control
    assert CLAIM.startswith(agent_control.SENSITIVE)
    assert agent_control.decision([], 'a'*40, None, True, {GUARD})[0] == 'pending'


def test_retirement_executes_exact_guard(retirement):
    evaluate, _ = retirement
    Path('tests').mkdir()
    guard = Path('tests/test_demo.py')
    guard.write_text('import pytest\ndef test_reject_old(): pytest.skip("missing proof")\n')
    with pytest.raises(ValueError):
        evaluate(local=True, after={GUARD: 'collected'})
    guard.write_text('from src.demo import Writer\ndef test_reject_old(): assert not hasattr(Writer, "inline")\n')
    assert evaluate(local=True, after={GUARD: 'collected'}) == evaluate()
