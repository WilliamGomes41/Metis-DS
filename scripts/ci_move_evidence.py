"""Read only revision-bound proof from the dedicated pull_request workflows."""
import hashlib
import io
import json
import os
import subprocess
import time
import xml.etree.ElementTree as ET
import zipfile

# A successful workflow alone cannot stand in for an executed test.
WORKFLOWS = {
    'docling': ('docling-acceptance.yml', {
        'docling-real.xml': 'tests.test_docling_real_pdf',
    }),
    'bend': ('bend-proof.yml', {
        'bend-experiment.xml': 'tests.test_bend_experiment',
        'bend-pr-d2.xml': 'tests.test_pr_d2_second_review_retirement',
    }),
}


def api(path, *, binary=False):
    data = subprocess.check_output(['gh', 'api', f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"])
    return data if binary else json.loads(data)


def report_cases(data, merge, reports):
    found = set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if (sorted(archive.namelist()) != sorted(['merge.txt', *reports])
                or any(info.file_size > 8_000_000 for info in archive.infolist())
                or archive.read('merge.txt').decode().strip() != merge):
            raise ValueError('Invalid proof archive or wrong merge')
        for filename, module in reports.items():
            root = ET.fromstring(archive.read(filename))
            if root.tag != 'testsuites' or len(root) != 1 or root[0].tag != 'testsuite':
                raise ValueError('Invalid JUnit suite')
            suite = root[0]
            cases = suite.findall('testcase')
            if (not cases or suite.get('tests') != str(len(cases))
                    or any(suite.get(key) != '0' or root.find('.//' + tag) is not None
                           for key, tag in [('skipped', 'skipped'), ('failures', 'failure'), ('errors', 'error')])):
                raise ValueError('Incomplete dedicated test run')
            for case in cases:
                name = case.attrib['classname']
                if name == module or name.startswith(module + '.'):
                    identity = (name, case.attrib['name'])
                    if identity in found:
                        raise ValueError('Duplicate dedicated proof')
                    found.add(identity)
    return found


def dedicated(kind, head, merge):
    workflow, reports = WORKFLOWS[kind]
    endpoint = f'actions/workflows/{workflow}/runs?event=pull_request&head_sha={head}&per_page=100'
    deadline = time.monotonic() + 1800
    while True:
        candidates = [r for r in api(endpoint)['workflow_runs']
                      if r['head_sha'] == head and r['event'] == 'pull_request'
                      and r['path'] == '.github/workflows/' + workflow
                      and r['head_repository']['full_name'] == os.environ['GITHUB_REPOSITORY']
                      and any(str(pr['number']) == os.environ['MOVE_PR'] for pr in r['pull_requests'])]
        if not candidates:
            raise ValueError(f'No matching {workflow} run')
        run = max(candidates, key=lambda r: r['id'])
        if run['status'] == 'completed':
            break
        if time.monotonic() >= deadline:
            raise ValueError(f'No completed proof from {workflow}')
        time.sleep(20)
    if run['conclusion'] != 'success':
        raise ValueError(f"Unsuccessful {workflow} run {run['id']}")
    # A partial retry can leave the successful producer on an older attempt.
    job_name = 'real-pdf' if kind == 'docling' else 'proof'
    page = api(f"actions/runs/{run['id']}/jobs?filter=all&per_page=100")
    if len(page['jobs']) != page['total_count']:
        raise ValueError('Incomplete job history')
    jobs = [job for job in page['jobs'] if job['name'] == job_name]
    latest = max(job['run_attempt'] for job in jobs)
    job, = [job for job in jobs if job['run_attempt'] == latest]
    if job['conclusion'] != 'success' or not 1 <= latest <= run['run_attempt']:
        raise ValueError('Missing successful proof job')
    name = f"move-{kind}-{job['run_attempt']}"
    artifacts = api(f"actions/runs/{run['id']}/artifacts?name={name}")['artifacts']
    if len(artifacts) != 1 or artifacts[0]['expired'] or artifacts[0]['name'] != name:
        raise ValueError(f'Missing or ambiguous {name}')
    artifact = artifacts[0]
    data = api(f"actions/artifacts/{artifact['id']}/zip", binary=True)
    if artifact['digest'] != 'sha256:' + hashlib.sha256(data).hexdigest():
        raise ValueError('Wrong artifact digest')
    print(f"Checking {name} from run {run['id']} artifact {artifact['id']}")
    return report_cases(data, merge, reports)


LOCAL_CONTEXT = 'metis/local-source-proof'
LOCAL_CASES = tuple(
    'tests/test_annotation_strength_label_pdf.py::'
    f'test_original_smetten_pdf_strength_label_reaches_review[{mode}]'
    for mode in ('automatic', 'manual')
)


def local_description(pr, base, head):
    payload = json.dumps([str(pr), base, head, LOCAL_CASES, 'legacy-comparison'], separators=(',', ':'))
    return '2 passed / legacy-comparison / sha256:' + hashlib.sha256(payload.encode()).hexdigest()


def local_body(pr, base, head):
    return (f'{LOCAL_CONTEXT}\nPR #{pr} / base {base} / head {head}\n'
            + local_description(pr, base, head))


def verify_local(base, head):
    pr = os.environ['MOVE_PR']
    if os.environ['GITHUB_REPOSITORY'] != 'WilliamGomes41/Metis-DS' or not pr.isdecimal():
        raise ValueError('Unexpected local source proof scope')
    comments = api(f'issues/{pr}/comments?per_page=100')
    if len(comments) >= 100:
        raise ValueError('Incomplete local source proof history')
    proofs = [c for c in comments if c['user']['login'] == 'WilliamGomes41'
              and c['body'].startswith(LOCAL_CONTEXT)]
    if (not proofs or proofs[-1]['created_at'] != proofs[-1]['updated_at']
            or proofs[-1]['body'] != local_body(pr, base, head)):
        raise ValueError('Missing revision-bound local source proof')


def supplemental(report, status, paths, head, merge, base):
    """read_suite already validated this XML against ordered, unique node IDs."""
    result = set()
    pending = set()
    strict = {}
    for group in json.loads(report.read_text())['shards']:
        for node in group.get('strict_xfails', []):
            if node in strict or node not in group['selected']:
                raise ValueError('Invalid strict xfail manifest')
            strict[node] = len(group['selected'])
    root = ET.parse(report.with_suffix('.xml'))
    for node, case in zip(status, root.iter('testcase'), strict=True):
        if node.partition('::')[0] not in paths or status[node] != 'skipped':
            continue
        skip, = case.findall('skipped')
        if skip.get('type') == 'pytest.xfail':
            prop, = case.findall("./properties/property[@name='metis_move_proof']")
            if node not in strict or prop.get('value') != f'strict_xfail/{strict[node]}':
                raise ValueError(f'Unverified xfail for {node}')
            result.add(node)
        else:
            pending.add((node, case.attrib['classname'], case.attrib['name']))
    local = {node for node, _, _ in pending if node in LOCAL_CASES}
    if local:
        verify_local(base, head)
        result.update(local)
    for kind, (_, reports) in WORKFLOWS.items():
        required = [(node, (name, test)) for node, name, test in pending
                    if node.partition('::')[0].removesuffix('.py').replace('/', '.') in reports.values()]
        if required:
            cases = dedicated(kind, head, merge)
            for node, identity in required:
                if identity not in cases:
                    raise ValueError(f'Missing {kind} proof for {node}')
                result.add(node)
    return result
