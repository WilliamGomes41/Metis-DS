"""Typed Nox reads against real PostgreSQL and Chromium.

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
    yield from browser_server(tmp_path_factory.mktemp('commands'), 'tests.browser_nox_commands_fixture:app')


def test_context(workplace):
    check(workplace, 'context')


def test_stale(workplace):
    check(workplace, 'stale')


def test_deny(workplace):
    check(workplace, 'deny')


def test_no_model(workplace):
    check(workplace, 'local')


def test_help_only_on_request(workplace):
    check(workplace, 'explicit')


def test_navigate_existing(workplace):
    check(workplace, 'navigate')
