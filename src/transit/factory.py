#!/usr/bin/env python3
"""factory.py - build the configured transit provider.

Dispatches on transit.provider in config.yaml:
    "jsonapi" -> providers.jsonapi.JsonApiProvider
    "gtfsrt"  -> providers.gtfsrt.GtfsRtProvider

Anything else is a config error, raised as ProviderError with
the bad value named, not a silent fallback to some default
agency.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from transit.providers.base import ProviderError  # noqa: E402
from transit.providers.gtfsrt import GtfsRtProvider  # noqa: E402
from transit.providers.jsonapi import JsonApiProvider  # noqa: E402


def make_provider(cfg, data_dir):
    """Return the Provider instance the config asks for."""
    transit = cfg.get("transit") or {}
    kind = str(transit.get("provider") or "jsonapi").lower()
    if kind == "jsonapi":
        return JsonApiProvider(transit)
    if kind == "gtfsrt":
        tz_name = (cfg.get("home") or {}).get("timezone")
        return GtfsRtProvider(transit, data_dir, tz_name=tz_name)
    raise ProviderError(
        "unknown transit.provider %r (expected 'jsonapi' or "
        "'gtfsrt')" % kind)
