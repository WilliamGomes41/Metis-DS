"""One movable Nox over the real PostgreSQL console, without Live."""
from tests.test_nox_shell import check, console_browser_env, pytestmark  # noqa: F401


def test_gesture(console_browser_env):
    check(console_browser_env, 'gesture')


def test_placement(console_browser_env):
    check(console_browser_env, 'placement')


def test_balloon(console_browser_env):
    check(console_browser_env, 'balloon')


def test_detach(console_browser_env):
    check(console_browser_env, 'detach')


def test_help_only_on_request(console_browser_env):
    check(console_browser_env, 'silent')
