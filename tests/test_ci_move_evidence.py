"""Cross-workflow CI evidence contract.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import hashlib
import io
import json
import zipfile

import pytest

from scripts import ci_move_evidence as evidence
from scripts import ci_move_proof as proof

MODULE = 'tests.test_docling_real_pdf'
PATH = 'tests/test_docling_real_pdf.py'
CASE = PATH + '::test_pdf[mode::x]'
XML = f"""<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">
<testcase classname="{MODULE}" name="test_pdf[mode::x]"></testcase></testsuite></testsuites>"""


def archive(xml=XML, merge='merge'):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('merge.txt', merge)
        z.writestr('docling-real.xml', xml)
    return out.getvalue()


@pytest.mark.parametrize('bad', [
    XML.replace('tests="1"', 'tests="0"'),
    XML.replace('</testcase>', '<skipped/></testcase>'),
    XML.replace('</testcase>', '<error/></testcase>'),
    XML.replace('</testcase>', '<failure/></testcase>'),
    XML.replace('tests="1"', 'tests="2"').replace('</testsuite>', f'<testcase classname="{MODULE}" name="test_pdf[mode::x]"/></testsuite>'),
])
def test_bad_archive(bad):
    with pytest.raises(ValueError):
        evidence.report_cases(archive(bad), 'merge', evidence.WORKFLOWS['docling'][1])


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv('MOVE_PR', '42')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'owner/repo')
    run = dict(path='.github/workflows/docling-acceptance.yml', head_sha='head', id=2,
               event='pull_request', pull_requests=[dict(number=42)], status='completed',
               conclusion='success', run_attempt=3, head_repository=dict(full_name='owner/repo'))
    data = archive()
    artifact = dict(name='move-docling-3', id=14, expired=False,
                    digest='sha256:' + hashlib.sha256(data).hexdigest())
    def api(path, binary=False):
        if binary:
            assert path == 'actions/artifacts/14/zip'
            return data
        if path.startswith('actions/workflows/'):
            return dict(workflow_runs=[dict(run, id=1), run])
        if path == 'actions/runs/2/jobs?filter=all&per_page=100':
            return dict(total_count=2, jobs=[dict(name='real-pdf', conclusion='success', run_attempt=3),
                                             dict(name='real-pdf', conclusion='failure', run_attempt=2)])
        assert path == 'actions/runs/2/artifacts?name=move-docling-3'
        return dict(artifacts=[artifact])
    monkeypatch.setattr(evidence, 'api', api)
    return run, artifact


@pytest.mark.parametrize('field,value', [
    ('event', 'push'), ('head_sha', 'old'), ('pull_requests', []), ('path', 'other'),
    ('conclusion', 'failure'), ('head_repository', dict(full_name='fork/repo')),
    ('expired', True), ('name', 'move-docling-1'), ('digest', 'invalid'),
])
def test_wrong_run_or_artifact(service, field, value):
    run, artifact = service
    (run if field in run else artifact)[field] = value
    with pytest.raises(ValueError):
        evidence.dedicated('docling', 'head', 'merge')


def test_reject_other_merge(service):
    with pytest.raises(ValueError):
        evidence.dedicated('docling', 'head', 'other')


def supplement(tmp_path, case=CASE, *, confirmed=True, xml='<skipped type="pytest.skip"/>'):
    report = tmp_path/'suite.json'
    report.write_text(json.dumps({'shards': [{'selected': [case], 'strict_xfails': [case] if confirmed else []}]}))
    report.with_suffix('.xml').write_text(XML.replace('mode::x', case.split('[')[1][:-1]).replace(
        '</testcase>', xml + '</testcase>'))
    return evidence.supplemental(report, {case: 'skipped'}, {PATH}, 'head', 'merge', 'base')


def test_exact_proof_only(tmp_path, service):
    extra = supplement(tmp_path)
    proof.verify({PATH}, {CASE: 'skipped'}, [], extra)
    with pytest.raises(ValueError):
        supplement(tmp_path, CASE.replace('mode::x', 'other'))
    with pytest.raises(ValueError):
        proof.verify({PATH}, {CASE: 'failed'}, [], extra)


def test_xfail_needs_real_call_and_shard_size(tmp_path):
    xml = '<skipped type="pytest.xfail"/><properties><property name="metis_move_proof" value="strict_xfail/1"/></properties>'
    assert supplement(tmp_path, xml=xml) == {CASE}
    with pytest.raises(ValueError):
        supplement(tmp_path, xml=xml, confirmed=False)
    for bad in [xml.replace('/1', '/2'), xml.replace('strict_xfail', 'passed'), xml.split('<properties>')[0]]:
        with pytest.raises(ValueError):
            supplement(tmp_path, xml=bad)


def test_partial_retry_uses_the_successful_producer_attempt(service):
    service[0]['run_attempt'] = 4
    assert (MODULE, 'test_pdf[mode::x]') in evidence.dedicated('docling', 'head', 'merge')


def test_no_fallback_to_older_success(service, monkeypatch):
    original = evidence.api

    def failed(path, **kwargs):
        response = original(path, **kwargs)
        if '/jobs?' in path:
            response['jobs'][0]['conclusion'] = 'failure'
            response['jobs'][1]['conclusion'] = 'success'
        return response

    monkeypatch.setattr(evidence, 'api', failed)
    with pytest.raises(ValueError, match='successful proof job'):
        evidence.dedicated('docling', 'head', 'merge')


@pytest.mark.parametrize('bad', ['creator', 'pr', 'head', 'base', 'missing', 'retry', 'context', 'edited', 'truncated', None])
def test_local_source_proof(tmp_path, monkeypatch, bad):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'WilliamGomes41/Metis-DS')
    monkeypatch.setenv('MOVE_PR', '17')
    comment = dict(user={'login': 'WilliamGomes41'}, created_at='then', updated_at='then',
                   body=evidence.local_body('17', 'base', 'head'))
    history = [comment]
    if bad == 'creator':
        comment['user']['login'] = 'another'
    if bad == 'context':
        comment['body'] = 'unrelated'
    if bad == 'missing':
        history.clear()
    if bad == 'retry':
        history.append(dict(comment, body=evidence.LOCAL_CONTEXT + ' failed'))
    if bad == 'edited':
        comment['updated_at'] = 'later'
    if bad == 'truncated':
        history *= 100
    if bad in ('pr', 'head', 'base'):
        args = dict(pr='17', head='head', base='base')
        args[bad] = 'other'
        comment['body'] = evidence.local_body(**args)
    monkeypatch.setattr(evidence, 'api', lambda path: history)
    report = tmp_path / 'suite.json'
    report.write_text('{"shards":[]}')
    nodes = (*evidence.LOCAL_CASES, evidence.LOCAL_CASES[0] + '-different')
    xml = '<testcase classname="a" name="b"><skipped type="pytest.skip"/></testcase>'
    report.with_suffix('.xml').write_text('<testsuite>' + xml * 3 + '</testsuite>')
    args = (report, dict.fromkeys(nodes, 'skipped'), {nodes[0].split('::')[0]}, 'head', 'merge', 'base')
    if bad:
        with pytest.raises(ValueError, match='local source proof'):
            evidence.supplemental(*args)
    else:
        assert evidence.supplemental(*args) == set(evidence.LOCAL_CASES)
