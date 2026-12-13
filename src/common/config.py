#!/usr/bin/env python3
"""config.py - load and validate an Overhead config.yaml.

The config file is the only place a location, a sector, a route
list, or a credential *reference* exists. Credentials themselves
are never in the config: fields like `client_id_env` name an
environment variable, and code resolves the value from the
environment at runtime. That keeps the config safe to share when
debugging, which the acceptance checks verify with a scan for
credential-shaped values.

Requires PyYAML (`pip install pyyaml`); everything else in the
commons is stdlib.
"""
import os
import re

try:
    import yaml
except ImportError as e:  # pragma: no cover
    raise SystemExit(
        "PyYAML is required: pip install pyyaml") from e

# Values that look like a pasted credential rather than a reference.
_SECRET_SHAPE = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{12,}|"
    r"ghp_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


class ConfigError(ValueError):
    pass


def load_config(path):
    """Load config.yaml, validate it, return the dict.

    Validation is deliberately small and strict about the things
    that silently produce a wrong sky: a missing home, a sector
    window that cannot match the fetch radius, surfaces whose
    orientation disagrees with their size (checked in
    surface.Surface), and credential-shaped values anywhere.
    """
    with open(path) as f:
        text = f.read()
    cfg = yaml.safe_load(text)
    if not isinstance(cfg, dict):
        raise ConfigError("config root must be a mapping")
    _scan_for_secrets(cfg, path="config")
    home = cfg.get("home") or {}
    for field in ("lat", "lon"):
        v = home.get(field)
        if not isinstance(v, (int, float)):
            raise ConfigError("home.%s is required (decimal degrees)"
                              % field)
    if not (-90 <= home["lat"] <= 90 and -180 <= home["lon"] <= 180):
        raise ConfigError("home lat/lon out of range")
    sector = cfg.get("sector") or {}
    dist = sector.get("max_distance_km", 30)
    radius_nm = sector.get("fetch_radius_nm", 20)
    if radius_nm * 1.852 < dist:
        raise ConfigError(
            "sector.fetch_radius_nm (%s nm = %.0f km) does not cover "
            "sector.max_distance_km (%s km); the feed would be asked "
            "for a smaller circle than the sector filters"
            % (radius_nm, radius_nm * 1.852, dist))
    # Surfaces validate themselves; importing here keeps config.py
    # usable without the surface module for pure-data checks.
    from .surface import load_surfaces
    load_surfaces(cfg)
    cfg["_path"] = os.path.abspath(path)
    return cfg


def _scan_for_secrets(obj, path):
    if isinstance(obj, str):
        if _SECRET_SHAPE.search(obj):
            raise ConfigError(
                "%s looks like a credential value. Config may only "
                "name environment variables (e.g. client_id_env), "
                "never hold the secret itself" % path)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_for_secrets(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _scan_for_secrets(v, "%s[%d]" % (path, i))


def env_value(cfg_section, env_field, default=None):
    """Resolve a credential from the environment by name.

    cfg_section is a config subsection (e.g. cfg['feeds']['opensky'])
    and env_field the key holding the variable name
    (e.g. 'client_id_env'). Returns the environment value or default.
    """
    name = (cfg_section or {}).get(env_field)
    if not name:
        return default
    return os.environ.get(name, default)


def home_latlon(cfg):
    h = cfg["home"]
    return float(h["lat"]), float(h["lon"])


def sector_cfg(cfg):
    s = dict(cfg.get("sector") or {})
    s.setdefault("bearing_deg", [0, 360])
    s.setdefault("max_distance_km", 30)
    s.setdefault("max_altitude_ft", 10000)
    s.setdefault("fetch_radius_nm", 20)
    s.setdefault("poll_interval_s", 30)
    s.setdefault("fix_freshness_s", 90)
    s.setdefault("dead_reckon_max_age_s", 120)
    return s
