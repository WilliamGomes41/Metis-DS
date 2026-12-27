"""Explicit source previews against real PostgreSQL and Chromium.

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
    yield from browser_server(tmp_path_factory.mktemp('source'), 'tests.browser_nox_source_fixture:app')


def test_request(workplace):
    check(workplace, 'request')


def test_bounded(workplace):
    check(workplace, 'bounded')


def test_multiple(workplace):
    check(workplace, 'multiple')


def test_refine(workplace):
    check(workplace, 'refine')


def test_handoff(workplace):
    check(workplace, 'handoff')


def test_isolation(workplace):
    check(workplace, 'isolation')
