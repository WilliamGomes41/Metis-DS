"""Nox artwork for Metis and the existing Nox button."""
import json
from hashlib import sha256
import os
from pathlib import Path

import pymupdf
import pytest

from src import care_companion_v1


BRAND = Path(__file__).resolve().parents[1] / "assets" / "brand"
pytestmark = [
    pytest.mark.pure_function,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]


def test_nox_illustration_has_transparent_background_and_visible_center():
    image = pymupdf.Pixmap(str(BRAND / "nox.png"))
    assert (image.width, image.height, image.alpha) == (1024, 1536, 1)
    for x in (0, image.width - 1):
        for y in (0, image.height - 1):
            assert image.pixel(x, y)[-1] < 8
    assert image.pixel(image.width // 2, image.height // 2)[-1] > 240


def test_nox_icon_fits_raad_and_keeps_its_gaze_hooks():
    markup = care_companion_v1.markup()
    assert 'class="care-nox"' in markup
    assert 'src="/brand/nox.png?v=' in markup
    assert 'width="1024" height="1536"' in markup
    assert 'aria-label="Open Nox: hulp, meldingen en weergavecontrole"' in markup
    assert "<svg" not in markup
    assert not (BRAND / "nox-raad.svg").exists()
    css = (BRAND / "console.css").read_text(encoding="utf-8")
    # Chromium checks the computed fit of the image inside the actual button.
    assert ".care-nox" in css and ".care-owl" not in css


def test_companion_scripts_are_versioned_by_content_at_fixed_mtime(tmp_path, monkeypatch):
    script = tmp_path / "care-companion.js"
    readiness = tmp_path / "page-readiness.js"
    monkeypatch.setattr(care_companion_v1, "SCRIPT", script)
    readiness.write_bytes(b"ready")
    assert 'src="/brand/care-companion.js"' in care_companion_v1.markup()
    for version in (b"first", b"other"):
        for path in (script, readiness):
            path.write_bytes(path.name.encode() + version)
            os.utime(path, (1, 1))
        markup = care_companion_v1.markup()
        for path in (script, readiness):
            assert f'/brand/{path.name}?v={sha256(path.read_bytes()).hexdigest()[:16]}' in markup


def test_nox_version_reuses_unchanged_image_and_refreshes_after_replacement(tmp_path, monkeypatch):
    image = tmp_path / "nox.png"
    monkeypatch.setattr(care_companion_v1, "NOX", image)
    assert 'src="/brand/nox.png"' in care_companion_v1.markup()

    reads = 0
    read_bytes = Path.read_bytes

    def track_read(path):
        nonlocal reads
        if path == image:
            reads += 1
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", track_read)
    for version, contents in enumerate((b"first", b"other"), start=1):
        # A replacement can keep the same timestamp and size in a deploy package.
        replacement = tmp_path / "replacement.png"
        replacement.write_bytes(contents)
        os.utime(replacement, (1, 1))
        replacement.replace(image)
        url = "/brand/nox.png?v=" + sha256(contents).hexdigest()[:16]
        for room in ("review", "ingest"):
            assert url in care_companion_v1.markup(room)
        assert reads == version


ASSETS = ("care-companion.js", "page-readiness.js", "nox.png")


@pytest.fixture
def assets(tmp_path, monkeypatch):
    paths = [tmp_path / name for name in ASSETS]
    for path in paths:
        path.write_bytes(b"first")
    monkeypatch.setattr(care_companion_v1, "SCRIPT", paths[0])
    monkeypatch.setattr(care_companion_v1, "NOX", paths[2])
    return paths


def test_two_renders_read_each_asset_once(assets, monkeypatch):
    reads = []
    original = Path.read_bytes

    def track(path):
        if path in assets:
            reads.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", track)
    for room in ("review", "ingest"):
        html = care_companion_v1.markup(room)
        for path in assets:
            assert f'src="/brand/{path.name}?v={sha256(b"first").hexdigest()[:16]}"' in html
    assert sorted(reads) == sorted(assets)


def test_asset_refresh_and_read_recovery(assets, monkeypatch):
    original = Path.read_bytes
    for target in assets:
        for content in (b"first", b"other"):
            replacement = target.with_suffix(".tmp")
            replacement.write_bytes(content)
            os.utime(replacement, (1, 1))
            replacement.replace(target)

            def fail(path):
                if path == target:
                    raise OSError("transient read error")
                return original(path)

            with monkeypatch.context() as patch:
                patch.setattr(Path, "read_bytes", fail)
                assert f'src="/brand/{target.name}"' in care_companion_v1.markup()
            expected = sha256(content).hexdigest()[:16]
            assert f'src="/brand/{target.name}?v={expected}"' in care_companion_v1.markup()


def test_asset_errors_keep_page_renderable(assets):
    for target in assets:
        target.unlink()
        html = care_companion_v1.markup()
        assert 'class="care-companion"' in html
        assert f'src="/brand/{target.name}"' in html
        for other in assets:
            if other != target:
                assert f'src="/brand/{other.name}?v=' in html
        target.write_bytes(b"first")


def _reviewed_pages():
    for path in (Path(__file__).parent / "characterization/golden").rglob("*.json"):
        page = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(page, dict) and "data-care-companion" in page.get("html", ""):
            yield page["html"]


def test_reviewed_golden_asset_versions():
    pages = list(_reviewed_pages())
    assert pages
    for html in pages:
        for name in ASSETS:
            assert f'src="/brand/{name}?v=ASSET_VERSION"' in html


def test_characterization_preserves_paths_and_tags(assets):
    from tests.characterization.conftest import _stable_nox_html

    pages = list(_reviewed_pages())
    assert pages
    for target in assets:
        previous = care_companion_v1.markup()
        stable = _stable_nox_html(previous)
        target.write_bytes(b"changed")
        current = care_companion_v1.markup()
        assert current != previous
        assert _stable_nox_html(current) == stable
        for expected in pages:
            html = expected
            for path in assets:
                html = html.replace(f"/brand/{path.name}?v=ASSET_VERSION", care_companion_v1._asset_url(path))
            assert _stable_nox_html(html) == expected
            assert _stable_nox_html(html.replace("/brand/" + target.name, "/other/" + target.name)) != expected
        if target.suffix == ".js":
            tag = f'<script src="{care_companion_v1._asset_url(target)}" defer></script>'
            assert tag in current
            assert _stable_nox_html(current.replace(tag, "")) != _stable_nox_html(current)
