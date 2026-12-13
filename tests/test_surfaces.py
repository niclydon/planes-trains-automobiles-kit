import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common.surface import Surface, get_surface, load_surfaces


def base(name="a", **kw):
    d = {"name": name, "width_px": 1024, "height_px": 600,
         "orientation": "landscape"}
    d.update(kw)
    return d


def test_landscape_ok():
    s = Surface(base())
    assert s.orientation == "landscape" and s.density == "full"
    assert s.max_labels == 12 and s.chip_lines == 3
    assert s.alerts == "card"  # profile default


def test_portrait_designed_not_rotated():
    s = Surface(base("p", width_px=480, height_px=640,
                     orientation="portrait", density="reduced",
                     alerts="card"))
    assert s.orientation == "portrait" and s.max_labels == 5
    assert s.chip_lines == 2 and s.alerts == "card"


def test_orientation_must_match_dimensions():
    with pytest.raises(ValueError):
        Surface(base(orientation="portrait"))  # 1024x600 is landscape


def test_density_presets_apply_and_override():
    s = Surface(base(density="codes-only"))
    assert s.chip_lines == 0 and s.max_labels == 0
    s2 = Surface(base(density="codes-only", max_labels=3))
    assert s2.max_labels == 3  # explicit value wins over the preset


def test_shared_role_forces_shared_room():
    s = Surface(base(role="shared"))
    assert s.shared_room is True and s.shared_reduction() is True


def test_unknown_values_rejected():
    with pytest.raises(ValueError):
        Surface(base(color="neon"))
    with pytest.raises(ValueError):
        Surface(base(density="everything"))


def test_font_floor():
    s = Surface(base(min_type_px=11))
    assert s.font_floor(8) == 11 and s.font_floor(14) == 14


def test_load_and_get():
    cfg = {"surfaces": [base("one"), base("two", density="minimal")]}
    surfaces = load_surfaces(cfg)
    assert [s.name for s in surfaces] == ["one", "two"]
    assert get_surface(cfg, "two").density == "minimal"
    with pytest.raises(KeyError):
        get_surface(cfg, "three")


def test_no_surfaces_loads_empty():
    assert load_surfaces({}) == []
