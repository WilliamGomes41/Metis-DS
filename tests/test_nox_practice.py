"""Local Nox practice against real PostgreSQL and Chromium.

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
    yield from browser_server(tmp_path_factory.mktemp('practice'), 'tests.browser_nox_fixture:app')


def test_walkthrough(workplace):
    check(workplace, 'practice_walkthrough')


def test_isolation(workplace):
    check(workplace, 'practice_isolation')


def test_return(workplace):
    check(workplace, 'practice_return')


def test_help_only_on_request(workplace):
    check(workplace, 'practice_help_only_on_request')


def test_practice_selection(workplace):
    check(workplace, 'practice_practice_selection')
