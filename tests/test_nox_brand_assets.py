"""Nox artwork for Metis and the existing Raad button."""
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
    assert 'aria-label="Open Raad: hulp, meldingen en weergavecontrole"' in markup
    assert "<svg" not in markup
    assert not (BRAND / "nox-raad.svg").exists()
    css = (BRAND / "console.css").read_text(encoding="utf-8")
    # Chromium checks the computed fit of the image inside the actual button.
    assert ".care-nox" in css and ".care-owl" not in css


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
