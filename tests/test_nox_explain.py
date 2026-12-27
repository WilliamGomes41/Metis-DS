"""Release-bound help against real PostgreSQL and Chromium.

# release-control-evidence: scope/belofte
# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: kwaliteit
# release-control-evidence: beschikbaarheid
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import pytest

from tests.test_browser_deploy_check import browser_server
from tests.test_nox_shell import check

pytestmark = pytest.mark.browser


@pytest.fixture(scope='module')
def workplace(tmp_path_factory):
    yield from browser_server(tmp_path_factory.mktemp('explain'), 'tests.browser_nox_explain_fixture:app')


def test_version(workplace):
    check(workplace, 'version')


def test_unknown(workplace):
    check(workplace, 'unknown')


def test_privacy(workplace):
    check(workplace, 'privacy')


def test_route(workplace):
    check(workplace, 'route')


def test_help_only_on_request(workplace):
    check(workplace, 'tree')


def test_domain_evidence(workplace):
    check(workplace, 'domain')
