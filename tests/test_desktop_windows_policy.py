"""Navigation and permission policy of the Metis Windows desktop shell.

The Electron entry point delegates its decisions to desktop/windows/policy.cjs,
which is plain Node and therefore testable without Electron.
"""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / 'desktop' / 'windows' / 'policy.cjs'
METIS = 'https://metis.example.org/'

pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='Node is required for the desktop policy')


def _policy(expression):
    script = f'const p = require({json.dumps(str(POLICY))}); process.stdout.write(JSON.stringify({expression}));'
    return json.loads(subprocess.run(['node', '-e', script], check=True, capture_output=True, text=True).stdout)


def test_same_origin_popups_stay_in_the_authenticated_app():
    assert _policy(f'p.popupTarget("https://metis.example.org/annotations/original?document=x", {json.dumps(METIS)})') == 'app'
    assert _policy('p.popupTarget("http://127.0.0.1:8000/review?x=1", "http://127.0.0.1:8000/")') == 'app'


def test_other_popups_go_to_the_system_browser_or_nowhere():
    assert _policy(f'p.popupTarget("https://example.com/a", {json.dumps(METIS)})') == 'external'
    assert _policy(f'p.popupTarget("mailto:team@example.org", {json.dumps(METIS)})') == 'external'
    assert _policy(f'p.popupTarget("file:///etc/passwd", {json.dumps(METIS)})') == 'blocked'
    assert _policy('p.popupTarget("https://metis.example.org/x", "")') == 'external'


def test_external_targets_allow_https_and_mailto_only():
    assert _policy('p.externalTarget("https://example.com/a")') == 'https://example.com/a'
    assert _policy('p.externalTarget("mailto:team@example.org?subject=Hallo")') == 'mailto:team@example.org?subject=Hallo'
    for url in ('http://example.com/', 'https://user:pw@example.com/', 'file:///c:/x', 'javascript:alert(1)', 'not a url'):
        assert _policy(f'p.externalTarget({json.dumps(url)})') is None, url


def test_only_clipboard_writes_from_metis_are_permitted():
    allowed = f'p.permissionAllowed("clipboard-sanitized-write", "https://metis.example.org", {json.dumps(METIS)})'
    assert _policy(allowed) is True
    for permission, origin in (
        ('clipboard-sanitized-write', 'https://example.com'),
        ('clipboard-read', 'https://metis.example.org'),
        ('media', 'https://metis.example.org'),
        ('notifications', 'https://metis.example.org'),
    ):
        expression = f'p.permissionAllowed({json.dumps(permission)}, {json.dumps(origin)}, {json.dumps(METIS)})'
        assert _policy(expression) is False, (permission, origin)
    assert _policy('p.permissionAllowed("clipboard-sanitized-write", "https://metis.example.org", "")') is False


def test_only_metis_and_entra_sign_in_may_load_inside_the_app():
    for url in ('https://metis.example.org/review', 'https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize'):
        assert _policy(f'p.inAppTarget({json.dumps(url)}, {json.dumps(METIS)})') is True, url
    for url in ('https://example.com/', 'https://metis.example.org.evil.test/', 'mailto:a@example.org', '', 'about:blank'):
        assert _policy(f'p.inAppTarget({json.dumps(url)}, {json.dumps(METIS)})') is False, url
    assert _policy('p.inAppTarget("https://metis.example.org/review", "")') is False
