"""Nox in Chromium on the signed-in PostgreSQL console."""
import os
import subprocess

import pytest

from tests.test_browser_deploy_check import browser_server

# The suite partition uses Playwright's own Chromium. The separate browser
# job also supplies an explicit executable.
pytestmark = pytest.mark.skipif(not os.environ.get('METIS_PLAYWRIGHT_MODULE'),
                                reason='Requires Playwright with Chromium')


@pytest.fixture(scope='module')
def console_browser_env(tmp_path_factory):
    yield from browser_server(tmp_path_factory.mktemp('nox'), 'tests.browser_nox_fixture:app')


def check(console_browser_env, case):
    root, env = console_browser_env
    subprocess.run([env.get('METIS_BROWSER_NODE', 'node'), 'tests/browser_nox.cjs', case],
                   env=env, cwd=root, check=True, timeout=100)


def test_single_owl(console_browser_env):
    check(console_browser_env, 'single')


def test_preserve_help(console_browser_env):
    check(console_browser_env, 'help')


def test_offline(console_browser_env):
    check(console_browser_env, 'offline')


def test_help_only_on_request(console_browser_env):
    check(console_browser_env, 'cards')
