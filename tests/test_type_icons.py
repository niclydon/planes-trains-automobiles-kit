"""Type-icon tests for render/type_icons.py and the shipped set.

The contract pinned here: designators map to the eleven shipped
categories, unlisted designators fall back by class, a carrier
logo (builder-supplied only; the kit ships none) beats the type
silhouette, and every missing file degrades to no icon rather
than an error.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from render import type_icons


def test_shipped_categories():
    cases = {
        "B738": "airliner-narrowbody",
        "A21N": "airliner-narrowbody",
        "B789": "airliner-widebody",
        "A359": "airliner-widebody",
        "E190": "regional-jet",
        "GLF5": "bizjet-large",
        "C525": "bizjet-light",
        "C172": "ga-highwing",
        "P28A": "ga-lowwing",
        "C402": "twin-prop",
        "DH8D": "twin-prop",
        "R44": "heli-light",
        "H145": "heli-twin",
        "H60": "heli-heavy",
    }
    for code, cat in cases.items():
        assert type_icons.category_for(code) == cat, code


def test_designators_normalized():
    assert type_icons.category_for(" b738 ") == "airliner-narrowbody"
    assert type_icons.category_for("b738") == "airliner-narrowbody"


def test_unlisted_designator_falls_back_by_class():
    assert type_icons.category_for("ZZZZ") == "ga-lowwing"
    assert type_icons.category_for("ZZZZ", helicopter=True) == "heli-light"
    assert type_icons.category_for(None) == "ga-lowwing"


def test_missing_icons_dir_degrades():
    nowhere = "/nonexistent-icons-dir"
    assert type_icons.category_for("B738", icons_dir=nowhere) is None
    assert type_icons.type_icon("B738", icons_dir=nowhere) is None
    icon, kind = type_icons.chip_icon("ASA123", "B738",
                                      icons_dir=nowhere)
    assert icon is None and kind is None


def test_type_icon_is_alpha_silhouette():
    icon = type_icons.type_icon("B738", size_px=28)
    assert icon is not None
    assert icon.size == (28, 28) and icon.mode == "RGBA"
    alpha = icon.getchannel("A")
    lo, hi = alpha.getextrema()
    assert lo == 0 and hi == 255   # transparent ground, opaque shape


def test_carrier_logo_rules(tmp_path):
    from PIL import Image
    Image.new("RGBA", (8, 8), (200, 30, 30, 255)).save(
        str(tmp_path / "ASA.png"))
    logos = str(tmp_path)
    assert type_icons.carrier_logo("ASA123", logos) is not None
    # No logos dir configured: never a logo, out of the box.
    assert type_icons.carrier_logo("ASA123", None) is None
    # A registration-style callsign has no carrier.
    assert type_icons.carrier_logo("N123AB", logos) is None
    # A carrier with no supplied mark: None, not an error.
    assert type_icons.carrier_logo("DLH123", logos) is None


def test_chip_icon_precedence(tmp_path):
    from PIL import Image
    Image.new("RGBA", (8, 8), (200, 30, 30, 255)).save(
        str(tmp_path / "ASA.png"))
    icon, kind = type_icons.chip_icon("ASA123", "B738",
                                      logos_dir=str(tmp_path))
    assert kind == "logo" and icon is not None
    icon, kind = type_icons.chip_icon("ASA123", "B738")
    assert kind == "type" and icon is not None
    icon, kind = type_icons.chip_icon("N123AB", "C172")
    assert kind == "type" and icon is not None
