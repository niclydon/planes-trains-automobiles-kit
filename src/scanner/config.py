"""config.py - the scanner family's slice of the kit config.

The scanner section of config.yaml (see config.example.yaml):

  scanner:
    enabled: true
    store_file: "scanner.db"        # in the data directory
    glossary_file: "glossary.db"    # ditto
    atc_feed_id: "atc-tower"        # the ATC feed, if any
    catalog_file: null              # optional incident catalog
    feeds:
      - {id: county-fire, kind: watch_dir,
         path: "feeds/county-fire", enabled: true,
         alert_kinds: [working_fire, structure_fire]}
    triage:
      extra_rules: {kind: [regex, ...]}
      stem_variants: {place: [asr garble, ...]}
      local_watch: {tier1: [...], tier2: [...],
                    context_words: [...]}
    glossary:
      excluded_feeds: [atc-tower]
      seed_terms: [{term: ..., meaning: ..., ...}]
    alerts_out: "scanner-alerts.json"   # producer output, in
                                        # the data directory

Feed kinds are file and watch_dir ONLY. Any other kind is a
hard error at load: hosted calls APIs (Broadcastify Calls,
OpenMHz) are not kit sources - their content is licensed for
the subscriber's own use and never shareable, so a config
that names one fails loudly instead of half-working. See
docs/scanner-api.md for the boundary.
"""

from __future__ import annotations

import os

FEED_KINDS = ("file", "watch_dir")


def scanner_section(cfg: dict) -> dict:
    return (cfg or {}).get("scanner") or {}


def data_dir(cfg: dict) -> str:
    paths = (cfg or {}).get("paths") or {}
    return paths.get("data_dir") or "."


def _in_data_dir(cfg: dict, name: str | None, default: str) -> str:
    name = name or default
    if os.path.isabs(name):
        return name
    return os.path.join(data_dir(cfg), name)


def store_path(cfg: dict) -> str:
    return _in_data_dir(cfg, scanner_section(cfg).get("store_file"),
                        "scanner.db")


def glossary_path(cfg: dict) -> str:
    return _in_data_dir(cfg, scanner_section(cfg).get("glossary_file"),
                        "glossary.db")


def alerts_out_path(cfg: dict) -> str:
    return _in_data_dir(cfg, scanner_section(cfg).get("alerts_out"),
                        "scanner-alerts.json")


def catalog_path(cfg: dict) -> str | None:
    name = scanner_section(cfg).get("catalog_file")
    if not name:
        return None
    return _in_data_dir(cfg, name, "catalog.db")


def atc_feed_id(cfg: dict) -> str:
    return scanner_section(cfg).get("atc_feed_id") or "atc"


def feeds(cfg: dict) -> list[dict]:
    """Validated feed dicts. Raises ValueError on a feed kind
    the kit does not ingest (see module docstring)."""
    out = []
    for feed in scanner_section(cfg).get("feeds") or []:
        if not isinstance(feed, dict) or not feed.get("id"):
            raise ValueError("scanner feed entries need an id")
        kind = feed.get("kind") or "watch_dir"
        if kind not in FEED_KINDS:
            raise ValueError(
                "scanner feed %r: kind %r is not a kit source; "
                "the kit scanner ingests own-receiver files "
                "only (file / watch_dir). Hosted calls APIs are "
                "estate-side integrations, not kit sources - "
                "see docs/scanner-api.md" % (feed["id"], kind))
        entry = dict(feed)
        entry["kind"] = kind
        path = entry.get("path")
        if path and not os.path.isabs(path):
            entry["path"] = os.path.join(data_dir(cfg), path)
        out.append(entry)
    return out


def feed_alert_kinds(cfg: dict) -> dict:
    """{feed_id: frozenset(kinds) | None} for the producer.

    A feed with an alert_kinds list is restricted to it; a
    feed without one is unrestricted (None); a DISABLED feed
    maps to the empty set (never produces cards). Feeds absent
    from the config are absent from the mapping, and the
    producer treats those as unrestricted - opt-in restriction
    is expressed per feed, in the open."""
    out: dict = {}
    for feed in feeds(cfg):
        kinds = feed.get("alert_kinds")
        out[feed["id"]] = (frozenset(str(k) for k in kinds)
                           if kinds else None)
        if feed.get("enabled") is False:
            out[feed["id"]] = frozenset()
    return out


def triage_settings(cfg: dict) -> dict:
    """{extra_rules, local_watch, stem_variants} for ingest."""
    t = scanner_section(cfg).get("triage") or {}
    return {
        "extra_rules": t.get("extra_rules") or {},
        "local_watch": t.get("local_watch") or {},
        "stem_variants": t.get("stem_variants") or {},
    }


def glossary_settings(cfg: dict) -> dict:
    g = scanner_section(cfg).get("glossary") or {}
    return {
        "excluded_feeds": tuple(g.get("excluded_feeds") or ()),
        "seed_terms": g.get("seed_terms") or [],
    }
