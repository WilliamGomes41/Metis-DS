"""Nox artwork for Metis and the existing Raad button."""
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
    assert ".care-nox" in css and "object-fit: contain" in css
    assert ".care-owl" not in css
