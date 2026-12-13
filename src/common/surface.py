#!/usr/bin/env python3
"""surface.py - surface profiles: one data layer, many displays.

A surface profile describes one physical display: its size,
orientation, colour capability, role, viewing distance, and the
reductions it applies to the shared view. Renderers take a
profile as an input and must:

  (a) frame the sector from the profile (its own centre/scale),
  (b) respect its layer list, label budget, and minimum type size
      (labels are dropped below the floor, never shrunk under it),
  (c) apply the shared-room reduction when flagged,
  (d) emit at exactly the profile's pixel size.

Profiles come from the `surfaces` list in config.yaml; see
config.example.yaml for the annotated schema and AGENT_GUIDE.md
ch. 7 for the design conversation that produces them.
"""

COLOR_MODES = ("full", "mono-blue", "mono", "eink-grey")
ROLES = ("primary-map", "companion", "ambient", "shared")
DENSITIES = ("full", "reduced", "minimal", "codes-only")
ALERT_MODES = ("map", "card", "page", "none")

# Density presets: what a density means when a profile does not
# spell out its own budgets. Explicit profile values always win.
DENSITY_PRESETS = {
    "full": {"max_labels": 12, "chip_lines": 3},
    "reduced": {"max_labels": 5, "chip_lines": 2},
    "minimal": {"max_labels": 2, "chip_lines": 1},
    "codes-only": {"max_labels": 0, "chip_lines": 0},
}

DEFAULTS = {
    "orientation": None,          # derived from width/height
    "color": "full",
    "role": "companion",
    "viewing_distance_m": 1.0,
    "min_type_px": 10,
    "shared_room": False,
    "layers": ["aircraft", "rail"],
    "density": "full",
    "max_labels": None,           # from density preset
    "alerts": "card",
    "frame": {},                  # {home_pixel, metres_per_pixel, center}
    "sink": {"type": "file", "path": "frames/surface.png"},
}


class Surface:
    """A validated surface profile with defaults applied."""

    def __init__(self, raw, view_defaults=None):
        if not isinstance(raw, dict):
            raise ValueError("surface profile must be a mapping")
        self.raw = dict(raw)
        merged = dict(DEFAULTS)
        merged.update({k: v for k, v in raw.items() if v is not None})
        self.name = merged.get("name")
        if not self.name:
            raise ValueError("surface profile needs a name")
        try:
            self.width = int(merged["width_px"])
            self.height = int(merged["height_px"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(
                "surface %r needs integer width_px/height_px" % self.name)
        if self.width <= 0 or self.height <= 0:
            raise ValueError("surface %r has non-positive size" % self.name)
        self.orientation = (merged.get("orientation")
                            or ("landscape" if self.width >= self.height
                                else "portrait"))
        if self.orientation not in ("landscape", "portrait"):
            raise ValueError("surface %r: bad orientation %r"
                             % (self.name, self.orientation))
        if (self.orientation == "landscape") != (self.width >= self.height):
            raise ValueError(
                "surface %r: orientation %s disagrees with %dx%d; "
                "a portrait surface is designed portrait, not rotated"
                % (self.name, self.orientation, self.width, self.height))
        self.color = merged["color"]
        if self.color not in COLOR_MODES:
            raise ValueError("surface %r: bad color %r"
                             % (self.name, self.color))
        self.role = merged["role"]
        if self.role not in ROLES:
            raise ValueError("surface %r: bad role %r"
                             % (self.name, self.role))
        self.viewing_distance_m = float(merged["viewing_distance_m"])
        self.min_type_px = int(merged["min_type_px"])
        self.shared_room = bool(merged["shared_room"])
        if self.role == "shared":
            self.shared_room = True
        self.layers = list(merged["layers"])
        self.density = merged["density"]
        if self.density not in DENSITIES:
            raise ValueError("surface %r: bad density %r"
                             % (self.name, self.density))
        preset = DENSITY_PRESETS[self.density]
        self.max_labels = (int(merged["max_labels"])
                           if merged.get("max_labels") is not None
                           else preset["max_labels"])
        self.chip_lines = preset["chip_lines"]
        self.alerts = merged["alerts"]
        if self.alerts not in ALERT_MODES:
            raise ValueError("surface %r: bad alerts %r"
                             % (self.name, self.alerts))
        # Framing: profile frame wins, then view defaults, then a
        # centred home at a scale that fits the sector roughly.
        frame = {}
        if view_defaults:
            frame.update(view_defaults)
        frame.update(merged.get("frame") or {})
        self.frame = frame
        self.sink = dict(merged["sink"])

    # -- derived helpers renderers use -------------------------------

    @property
    def size(self):
        return (self.width, self.height)

    def font_floor(self, wanted_px):
        """A font size that never goes below this surface's floor."""
        return max(int(wanted_px), self.min_type_px)

    def has_layer(self, layer):
        return layer in self.layers

    def shared_reduction(self):
        """Content restrictions for a surface other people can see.

        Shared surfaces show live traffic, not personal boards:
        no departure board for the user's own stops, no home
        label beyond the generic marker. Renderers check this.
        """
        return self.shared_room

    def home_pixel(self, home_latlon, projector=None):
        """Home's pixel on this surface.

        From the profile frame when set; otherwise projected.
        """
        hp = self.frame.get("home_pixel")
        if hp:
            return float(hp[0]), float(hp[1])
        if projector is not None:
            return projector.project(home_latlon[0], home_latlon[1])
        return (self.width / 2.0, self.height / 2.0)

    def __repr__(self):
        return ("<Surface %s %dx%d %s %s density=%s>"
                % (self.name, self.width, self.height,
                   self.orientation, self.color, self.density))


def load_surfaces(config):
    """All Surface objects from a loaded config dict."""
    view = config.get("view") or {}
    sky = view.get("sky") or {}
    defaults = {}
    if sky.get("home_pixel"):
        defaults["home_pixel"] = sky["home_pixel"]
    if sky.get("metres_per_pixel"):
        defaults["metres_per_pixel"] = sky["metres_per_pixel"]
    out = []
    seen = set()
    for raw in config.get("surfaces") or []:
        s = Surface(raw, view_defaults=defaults)
        if s.name in seen:
            raise ValueError("duplicate surface name %r" % s.name)
        seen.add(s.name)
        out.append(s)
    return out


def get_surface(config, name):
    for s in load_surfaces(config):
        if s.name == name:
            return s
    raise KeyError("no surface named %r in config" % name)
