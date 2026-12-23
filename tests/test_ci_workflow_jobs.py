"""Executable workflow contracts: failed browser retries must not repeat suites.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import os
import shlex
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.safe_load((ROOT/'.github/workflows'/name).read_text())


def test_browser_proofs_use_a_supported_stable_image_for_pinned_playwright():
    # Playwright 1.58.2 rejects Ubuntu 26.04 before any browser test can execute.
    # A floating image must not silently change this test dependency contract.
    for path in (ROOT/'.github/workflows').glob('*.yml'):
        for name, job in yaml.safe_load(path.read_text()).get('jobs', {}).items():
            if any(step.get('uses') == './.github/actions/install-test-browser'
                   for step in job.get('steps', [])):
                assert job['runs-on'] == 'ubuntu-24.04', (path.name, name)


def test_bend_console_comparison_provisions_and_requires_native_postgres():
    job = workflow('bend-proof.yml')['jobs']['proof']
    assert job['services']['postgres']['image'] == 'postgres:16'
    assert job['env']['METIS_TEST_POSTGRES_DSN']
    commands = [s.get('run', '') for s in job['steps']]
    preflight = next(i for i, cmd in enumerate(commands) if 'bash scripts/test_postgres.sh' in cmd)
    console_proof = next(i for i, cmd in enumerate(commands) if 'tests/test_pr_d2_second_review_retirement.py' in cmd)
    assert preflight < console_proof
    assert any('root.iter(\'skipped\')' in cmd for cmd in commands)


def test_browser_is_independent_and_the_test_check_uses_all_suite_shards():
    jobs = workflow('ci.yml')['jobs']
    shard_count = 10
    assert jobs['suite']['strategy']['matrix'] == {'shard': list(range(shard_count))}
    measure = next(step['run'] for step in jobs['suite']['steps']
                   if 'scripts/measure_test_suite.py' in step.get('run', ''))
    merge = next(step['run'] for step in jobs['test']['steps']
                 if 'scripts/ci_test_shards.py merge' in step.get('run', ''))
    assert f'--shard-count {shard_count}' in measure
    assert f'--count {shard_count} --python-version' in merge
    assert 'suite' not in jobs['browser']['needs']
    assert {'suite', 'browser', 'characterization-evidence'} <= set(jobs['test']['needs'])
    assert not any('pytest ' in s.get('run','') and 'browser' in s['run'] for s in jobs['test']['steps'])
    # upload-artifact v4 otherwise returns HTTP 409 when a failed job already
    # uploaded evidence. Retrying that job must replace its proof, not fail again.
    for name, job in jobs.items():
        if name == 'package':
            continue
        for step in job['steps']:
            if step.get('uses') == 'actions/upload-artifact@v4':
                assert step['with'].get('overwrite') is True, (name, step.get('name'))


def test_deployments_download_verified_package_before_azure_without_rerunning_suite():
    for name in ('deploy-test.yml', 'deploy-production.yml'):
        data = workflow(name)
        trigger = data.get('on', data.get(True))
        assert {'commit_sha', 'ci_run_id'} <= set(trigger['workflow_dispatch']['inputs'])
        steps = data['jobs']['deploy']['steps']
        commands = '\n'.join(s.get('run','') for s in steps)
        assert 'pytest -q' not in commands
        assert 'create_azure_deploy_package.sh' not in commands
        verify = next(i for i,s in enumerate(steps) if 'verified_deploy_artifact.py verify' in s.get('run',''))
        login = next(i for i,s in enumerate(steps) if s.get('uses') == 'azure/login@v2')
        assert verify < login
        download = next(s for s in steps if s.get('uses') == 'actions/download-artifact@v4')
        assert download['with']['run-id'] == '${{ inputs.ci_run_id }}'
        assert data['permissions']['actions'] == 'read'


def test_package_only_builds_on_main_after_all_existing_ci_gates():
    job = workflow('ci.yml')['jobs']['package']
    assert {'test', 'browser', 'characterization-evidence'} <= set(job['needs'])
    assert "github.event_name == 'push'" in job['if']
    assert "github.ref == 'refs/heads/main'" in job['if']
    commands = '\n'.join(s.get('run','') for s in job['steps'])
    assert 'bash scripts/create_azure_deploy_package.sh' in commands
    assert 'verified_deploy_artifact.py seal' in commands


def test_dependency_only_changes_trigger_docling_and_bend_proofs():
    for name in ('docling-acceptance.yml', 'bend-proof.yml'):
        events = workflow(name)[True]  # PyYAML reads the unquoted 'on' key as True.
        for event in (('pull_request', 'push') if name == 'bend-proof.yml' else ('pull_request',)):
            paths = events[event]['paths']
            assert 'dependencies/**' in paths
            assert 'requirements*.txt' in paths


def test_parallel_preflight_still_blocks_suite_and_required_status():
    jobs = workflow('ci.yml')['jobs']
    early = {'change-contract', 'architecture-boundaries'}
    assert not jobs['preflight'].get('needs')
    assert set(jobs['browser']['needs']) == early
    assert set(jobs['suite']['needs']) == early | {'preflight'}
    for name in ('suite', 'browser'):
        assert 'if' not in jobs[name]  # default success() on all dependencies
    assert 'preflight' in jobs['test']['needs']


def test_aggregation_only_starts_postgres_for_historical_reproductions():
    jobs = workflow('ci.yml')['jobs']
    for name in ('suite', 'browser', 'characterization-evidence'):
        assert jobs[name]['services']['postgres']['image'] == 'postgres:16'
    gate = jobs['test']
    install = next(step for step in gate['steps']
                   if step.get('name') == 'Install dependencies for conditional historical reproduction')
    condition = ("github.event_name == 'pull_request' && "
                 "(startsWith(github.head_ref, 'codex/d6a') || github.head_ref == 'fix/a08-review-completion')")
    assert install['if'] == condition
    assert gate['services']['postgres']['image'] == "${{ " + condition + " && 'postgres:16' || '' }}"


def test_baseline_requires_successful_main_push_on_exact_sha(tmp_path):
    step = next(s for s in workflow("ci.yml")["jobs"]["test"]["steps"] if s.get("id") == "baseline")
    sha = "a" * 40
    good = dict(id=42, head_sha=sha, head_branch="main", event="push",
                path=".github/workflows/ci.yml", status="completed", conclusion="success")
    other = [dict(good, id=1, **change) for change in (
        {"head_sha": "b" * 40}, {"event": "pull_request"}, {"head_branch": "topic"},
        {"path": ".github/workflows/other.yml"}, {"status": "in_progress"},
        {"conclusion": "failure"}, {"conclusion": "cancelled"}, {"conclusion": None},
    )]
    output = tmp_path / "output"
    # Model the observed GitHub response for a successful run absent from the filtered list.
    command = """
    gh() {
      case "$2" in
        *status=success*) echo '{"workflow_runs":[]}' ;;
        *) echo "$RESPONSE" ;;
      esac
    }
    """ + step["run"]
    for runs in ([], other, other + [good]):
        output.write_text("")
        env = dict(os.environ, GITHUB_OUTPUT=str(output), BASE_SHA=sha, GITHUB_REPOSITORY="test/repo",
                   RESPONSE=json.dumps({"workflow_runs": runs}))
        result = subprocess.run(["bash", "-ec", command], env=env, capture_output=True, text=True)
        if good in runs:
            assert result.returncode == 0, result.stderr
            assert output.read_text().strip() == "run_id=42"
        else:
            assert result.returncode != 0
            assert not output.read_text()


def test_browser_job_executes_explainer_and_discrepancy_cases():
    steps = workflow('ci.yml')['jobs']['browser']['steps']
    script, = [step['run'] for step in steps if step.get('id') == 'chromium']
    command, = [line for line in script.replace('\\\n', ' ').splitlines()
                if line.strip().startswith('pytest ')]
    args = shlex.split(command)
    for module in ('test_browser_metis_explained', 'test_ko_review_discrepancy_browser'):
        assert args.count(f'tests/{module}.py') == 1


def test_nox_suite_partition_selects_chromium_without_guideline_tests():
    """The full suite must run Nox even when the browser job already passed."""
    steps = workflow('ci.yml')['jobs']['suite']['steps']
    selection = next(step['run'] for step in steps if step.get('id') == 'selection')
    query = next(line for line in selection.splitlines() if line.startswith('jq -r '))
    expression = shlex.split(query.rstrip(' \\'))[2]

    def browser_flag(nodes):
        return subprocess.check_output(
            ['jq', '-r', expression], input=json.dumps({'selected': nodes}), text=True
        ).strip()

    static = ['tests/test_nox_brand_assets.py::test_nox_illustration_has_transparent_background_and_visible_center']
    assert browser_flag(static) == 'browser=false'
    for issue in (1660, 1662, 1664, 1666, 1668, 1670, 1672, 1674, 1676, 1678):
        proof = json.loads((ROOT / f'docs/change-contracts/{issue}-agent-proof.json').read_text())
        for node in proof['tests'].values():
            assert browser_flag([*static, node]) == 'browser=true', node
