"""CSS URLs must change with content, even when ZIP mtimes stay fixed.

Release-control markers identify these regression checks, not live evidence:
scope/belofte and releasebewijs cover content-versioned URLs; toegang checks
the public page/stylesheet route; slop keeps the existing shared renderer and
optional-assets behavior without another asset-serving mechanism.
"""
from __future__ import annotations
from tests.semantic_fixture_support import bind_fixture_selections

import hashlib
import os
import re

import pytest
from fastapi.testclient import TestClient

from src import console_presentation_v1 as presentation


pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


def _stylesheet_url(page: str) -> str:
    match = re.search(r'<link rel="stylesheet" href="([^"]+)"', page)
    assert match is not None
    return match.group(1)


def test_content_changes_url_with_identical_mtime_and_size(tmp_path, monkeypatch):
    monkeypatch.setattr(presentation, "BRAND_DIR", tmp_path)
    stylesheet = tmp_path / "console.css"
    stylesheet.write_bytes(b"a { color: red; }")
    os.utime(stylesheet, (1767225600, 1767225600))
    first_url = _stylesheet_url(presentation._page(""))
    assert first_url == _stylesheet_url(presentation._page("other page"))

    stylesheet.write_bytes(b"a { color: tan; }")
    os.utime(stylesheet, (1767225600, 1767225600))
    second_url = _stylesheet_url(presentation._page(""))
    assert first_url != second_url
    expected = hashlib.sha256(stylesheet.read_bytes()).hexdigest()[:16]
    assert second_url == f"/brand/console.css?v={expected}"


@pytest.mark.parametrize("path", ["/", "/login"])
def test_rendered_css_url_serves_current_navigation_styles(tmp_path, path, *, production_app, production_console):
    console = production_console(processing_binder=bind_fixture_selections,
        root=tmp_path,
        source_store=tmp_path / "sources" / "private",
        runtime=tmp_path / "output" / "runtime" / "operations-console",
    )
    with TestClient(production_app(console)) as client:
        page = client.get(path)
        assert page.status_code == 200
        url = _stylesheet_url(page.text)
        expected_css = (presentation.BRAND_DIR / "console.css").read_bytes()
        expected_version = hashlib.sha256(expected_css).hexdigest()[:16]
        assert url == f"/brand/console.css?v={expected_version}"
        response = client.get(url)
        assert response.status_code == 200
        assert response.content == expected_css
        assert response.headers["content-type"].startswith("text/css")
        assert ".rooms" in response.text
        assert ".home-tile" not in response.text


def test_page_still_renders_when_optional_brand_assets_are_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(presentation, "BRAND_DIR", tmp_path)
    assert _stylesheet_url(presentation._page("")) == "/brand/console.css"
