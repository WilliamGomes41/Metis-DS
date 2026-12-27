"""Confirmed annotation commands against real PostgreSQL and Chromium.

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
    yield from browser_server(tmp_path_factory.mktemp('annotate'), 'tests.browser_nox_annotate_fixture:app')


def test_parity(workplace):
    check(workplace, 'edit_parity')


def test_tasks(workplace):
    check(workplace, 'edit_tasks')


def test_stale(workplace):
    check(workplace, 'edit_stale')


def test_once(workplace):
    check(workplace, 'edit_once')


def test_selection(workplace):
    check(workplace, 'edit_selection')


def test_help_only_on_request(workplace):
    check(workplace, 'edit_help_only_on_request')


def test_preview_only(workplace):
    check(workplace, 'edit_preview_only')
