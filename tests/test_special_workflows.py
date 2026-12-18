"""PR evidence contracts for acceptance suites outside ordinary CI shards.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import os
from pathlib import Path
import subprocess

import pytest
import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'


@pytest.mark.parametrize('kind, workflow, job, reports', [
    ('docling', 'docling-acceptance.yml', 'real-pdf', ['docling-real.xml']),
    ('bend', 'bend-proof.yml', 'proof', ['bend-pr-d2.xml', 'bend-experiment.xml']),
])
def test_special_pr_proof(kind, workflow, job, reports, tmp_path):
    spec = yaml.safe_load((WORKFLOWS / workflow).read_text())
    assert 'tests/**' in spec[True]['pull_request']['paths']
    steps = spec['jobs'][job]['steps']
    upload, = [s for s in steps if s.get('with', {}).get('name') == 'move-' + kind + '-${{ github.run_attempt }}']
    assert upload['uses'] == 'actions/upload-artifact@v4'
    assert upload['if'] == "github.event_name == 'pull_request'"
    assert upload['with']['if-no-files-found'] == 'error'
    assert upload['with']['path'].splitlines() == ['output/merge.txt', *['output/' + f for f in reports]]
    before = steps[:steps.index(upload)]
    assert any(s.get('run') == 'git rev-parse HEAD > output/merge.txt' and s['if'] == upload['if']
               for s in before)
    commands = [s.get('run', '') for s in before]
    gate, = [cmd for cmd in commands if 'ET.parse(' in cmd]
    for report in reports:
        assert any('python -m pytest' in cmd and '--junitxml=output/' + report in cmd
                   for cmd in commands[:commands.index(gate)])
    if kind == 'bend':
        assert any('tests/test_bend_experiment.py --junitxml=output/bend-experiment.xml' in cmd
                   for cmd in commands)

    def verify():
        return subprocess.run(['bash', '-ec', gate], cwd=tmp_path,
                              env={**os.environ, 'RUNNER_TEMP': str(tmp_path)}).returncode

    paths = [tmp_path / 'output' / f for f in reports]
    if kind == 'docling':
        paths.append(tmp_path / 'docling-container-evidence/packaged-real.xml')
    cases = ''.join(f'<testcase name="case{i}"/>' for i in range(4))
    valid = f'<testsuite>{cases}</testsuite>'
    for path in paths:
        path.parent.mkdir(exist_ok=True)
        path.write_text(valid)
    assert verify() == 0
    for path in paths:
        path.write_text('<testsuite/>')
        assert verify() != 0
        path.write_text(f'<testsuite>{cases}<testcase><skipped/></testcase></testsuite>')
        assert verify() != 0
        if path.name == 'bend-experiment.xml':
            path.write_text('<testsuite><testcase name="only"/></testsuite>')
            assert verify() != 0
        path.write_text(valid)
