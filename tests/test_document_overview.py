"""MET-403 · Exercise real saved revisions and the editor in Chromium.

# release-control-evidence: scope/belofte
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import os
import subprocess

import pytest

from tests.test_browser_deploy_check import browser_server
from tests.test_nox_shell import check

pytestmark = pytest.mark.skipif(
    not os.environ.get("METIS_PLAYWRIGHT_MODULE"), reason="Requires Playwright with Chromium"
)


def run_overview(output, fixture):
    for root, env in browser_server(output, f"tests.browser_{fixture}_fixture:app"):
        subprocess.run(
            [env.get("METIS_BROWSER_NODE", "node"), "tests/browser_document_overview.cjs"],
            cwd=root, env=env, check=True, timeout=100,
        )
    return output


@pytest.fixture(scope="module")
def collection(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("METIS_TEST_OVERVIEW", "1")
        return run_overview(tmp_path_factory.mktemp("collection"), "guideline_selection")


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    return run_overview(tmp_path_factory.mktemp("small"), "saved_annotations")


@pytest.mark.parametrize("criterion", [f"OV{i:02}" for i in range(1, 19)])
def test_document_overview(criterion, request, tmp_path):
    if criterion == "OV15":
        for workplace in browser_server(tmp_path, "tests.browser_nox_commands_fixture:app"):
            check(workplace, "navigate")
        return
    fixture = "small" if criterion in {"OV01", "OV06", "OV07", "OV13"} else "collection"
    output = request.getfixturevalue(fixture)
    result = json.loads((output / "observed.json").read_text())
    if criterion == "OV01":
        assert not result["stepOneVisible"]
    elif criterion == "OV02":
        assert min(result[str(width)] for width in (320, 390, 1440)) >= 12
    elif criterion == "OV03":
        assert result["title"] == "Kennisobjecten in dit document (43)"
    elif criterion == "OV04":
        assert result["unique"] == 43
    elif criterion == "OV05":
        assert result["statuses"] == ["Alle (43)", "Concept (42)", "Gereed (1)"]
    elif criterion == "OV06":
        assert result["empty"] == "Nog geen kennisobjecten opgeslagen" and result["singleControls"] == 0
    elif criterion == "OV07":
        assert result["singleType"] == ["Bronvolgorde", "Laatst gewijzigd"]
    elif criterion == "OV08":
        assert result["latestSourceIndex"] == 42
    elif criterion == "OV09":
        assert result["pressed"] == ["Laatst gewijzigd"]
    elif criterion == "OV10":
        assert "Bronblok" in result["draft"] and result["draft"].count("Concept") == 1
    elif criterion == "OV11":
        assert result["returnPage"] == "2 van 2"
    elif criterion == "OV12":
        assert result["quote"] in result["selection"]
    elif criterion == "OV13":
        assert result["afterDelete"] == 2
    elif criterion == "OV14":
        assert result["checkCount"] == 43
    elif criterion == "OV16":
        for width in (320, 390, 1440):
            assert (output / f"overzicht-{width}.png").stat().st_size > 0
    elif criterion == "OV17":
        assert 0 < result["openDrafts"] < 42
    elif criterion == "OV18":
        assert result["pages"] == [40, 3]
