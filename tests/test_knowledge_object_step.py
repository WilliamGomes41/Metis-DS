"""MET-402. Real editor, authenticated Chromium and PostgreSQL.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import os
import subprocess

import pytest

from tests.test_browser_deploy_check import browser_server


@pytest.fixture(scope="module")
def browser_results(tmp_path_factory):
    if not os.environ.get("METIS_PLAYWRIGHT_MODULE"):
        pytest.skip("Requires the Chromium job")
    output = tmp_path_factory.mktemp("knowledge-object")
    results = {}

    def read(name):
        return json.loads((output / name).read_text())

    def observed(criterion):
        if criterion in {"AC50b", "AC50c", "AC50d", "AC50e", "AC50g"}:
            script, reports = "annotation_sharing_check", ["sharing-1440.json", "sharing-390.json"]
        elif criterion == "AC50" or criterion in {f"AC50{suffix}" for suffix in "hijklmnopqrstu"}:
            script, reports = "knowledge_source", ["knowledge-source.json"]
        else:
            script, reports = "knowledge_object_step", ["knowledge-object.json"]
        if script not in results:
            for root, env in browser_server(output, "tests.browser_knowledge_source_fixture:app"):
                subprocess.run([env.get("METIS_BROWSER_NODE", "node"), f"tests/browser_{script}.cjs"],
                               cwd=root, env=env, check=True, timeout=210)
            results[script] = [read(report) for report in reports]
        checks = [run[criterion] for run in results[script]]
        return all(value is True for value in checks)

    return observed


@pytest.mark.parametrize("criterion", (
    "AC40 AC41 AC42 AC42a AC42b AC42c AC43 AC44 AC45 AC46 AC47 AC48 AC49 AC50 AC50a "
    "AC50b AC50c AC50d AC50e AC50f AC50g AC51 AC52 AC53 AC54 AC55 AC56 AC57 AC58 AC59 AC61 AC63 "
    "AC50h AC50i AC50j AC50k AC50l AC50m AC50n AC50o AC50p AC50q AC50r AC50s AC50t AC50u"
).split())
def test_knowledge_object_step(browser_results, criterion):
    assert browser_results(criterion)
