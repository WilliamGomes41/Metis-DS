"""Nox speech with simulated local recognition against real PostgreSQL and Chromium.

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


def test_handsfree_sequence(workplace):
    check(workplace, 'handsfree')


def test_local_wake_word(workplace):
    check(workplace, 'wake')


def test_pause_and_stop(workplace):
    check(workplace, 'pause')


def test_long_session(workplace):
    # Simulated recognition cycles only. Physical device measurements are separate.
    check(workplace, 'cycles')


def test_changed_selection_and_typed_draft(workplace):
    check(workplace, 'dictation')
