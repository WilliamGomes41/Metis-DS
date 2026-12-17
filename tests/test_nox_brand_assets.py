"""Nox artwork for Metis and the existing Raad button."""
from pathlib import Path
from xml.etree import ElementTree

import pymupdf
import pytest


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
    icon = ElementTree.parse(BRAND / "nox-raad.svg").getroot()
    assert icon.tag == "{http://www.w3.org/2000/svg}svg"
    assert icon.get("viewBox") == "0 0 64 64"
    assert icon.get("aria-hidden") == "true"
    assert icon.get("focusable") == "false"
    assert "care-owl" in icon.get("class", "").split()
    pupils = [node for node in icon.iter() if "care-owl-pupil" in node.get("class", "").split()]
    assert len(pupils) == 2
