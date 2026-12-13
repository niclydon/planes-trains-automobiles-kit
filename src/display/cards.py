#!/usr/bin/env python3
"""cards.py - pushing a card to a big screen across the room.

Some displays are not yours to draw on pixel by pixel: a TV
interface, a shared wall display, a voice-assistant screen. For
those, the integration is a CARD: a small, fixed-shape object
the receiver renders in its own style, on the surfaces it
declares, for as long as its ttl says. This module defines the
kit's card contract, builds the sky card from poller state, and
posts cards over HTTP to a receiver the builder configures.

The contract (validate_card enforces exactly this):

    id        ^[a-z0-9][a-z0-9-]{0,31}$   stable per card; a
              repost with the same id replaces the card
    type      "inform" | "status"
    kicker    <= 12 chars, the small label over the title
    title     1..48 chars
    body      <= 6 lines, each <= 120 chars
    surfaces  non-empty list of surface names the receiver
              declares (e.g. ["ten-foot"])
    ttl_s     how long the receiver may keep showing it
    preempt   whether it may interrupt what is on screen

The kit ships no receiver and no vendor transport: the receiving
service is the builder's own (a small HTTP endpoint on a media
box, a home-automation webhook, a display daemon), and its
address and any shared secret come from config
(display.cards: endpoint, surfaces, secret_env) - never from
this file. post_card speaks plain JSON over HTTP POST; if your
receiver wants a different envelope, it is a small adapter in
your own code, not a fork of this contract.

The sky card (build_sky_card) fires only when the poller state
holds alerts - the same cool-aircraft selection the map and the
alert endpoints use - and it re-posts on an interval shorter
than its ttl, so a quiet sky lets the card expire on its own.
Clearing is the receiver's job at ttl expiry; send a replacement
card to replace, never a special "clear" the contract does not
define.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

CARD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
CARD_TYPES = ("inform", "status")
MAX_KICKER = 12
MAX_TITLE = 48
MAX_BODY_LINES = 6
MAX_LINE = 120
DEFAULT_CARD_ID = "sky-watch"
DEFAULT_SURFACES = ["ten-foot"]
DEFAULT_TTL_S = 180

FIRST_REASONS = ("widebody", "helicopter", "low", "close")
REASON_LABELS = {
    "widebody": "WIDEBODY",
    "helicopter": "HELICOPTER",
    "low": "LOW PASS",
    "close": "CLOSE PASS",
}


class CardError(ValueError):
    """A card that does not meet the contract."""


def validate_card(card):
    """Raise CardError unless the card meets the contract above.
    Returns the card, for chaining."""
    if not isinstance(card, dict):
        raise CardError("card must be an object")
    cid = card.get("id")
    if not isinstance(cid, str) or not CARD_ID_RE.match(cid):
        raise CardError("id must match %s" % CARD_ID_RE.pattern)
    if card.get("type") not in CARD_TYPES:
        raise CardError("type must be one of %s" % (CARD_TYPES,))
    kicker = card.get("kicker", "")
    if not isinstance(kicker, str) or len(kicker) > MAX_KICKER:
        raise CardError("kicker must be a string of <= %d chars"
                        % MAX_KICKER)
    title = card.get("title")
    if not isinstance(title, str) or not (1 <= len(title) <= MAX_TITLE):
        raise CardError("title must be 1..%d chars" % MAX_TITLE)
    body = card.get("body")
    if body is not None:
        if not isinstance(body, list) or len(body) > MAX_BODY_LINES:
            raise CardError("body must be a list of <= %d lines"
                            % MAX_BODY_LINES)
        for line in body:
            if not isinstance(line, str) or len(line) > MAX_LINE:
                raise CardError("body lines must be strings of "
                                "<= %d chars" % MAX_LINE)
    surfaces = card.get("surfaces")
    if not isinstance(surfaces, list) or not surfaces \
            or not all(isinstance(s, str) and s for s in surfaces):
        raise CardError("surfaces must be a non-empty list of names")
    ttl = card.get("ttl_s")
    if ttl is not None and (not isinstance(ttl, (int, float))
                            or ttl <= 0):
        raise CardError("ttl_s must be a positive number")
    if "preempt" in card and not isinstance(card["preempt"], bool):
        raise CardError("preempt must be a boolean")
    return card


def _reason_label(reasons):
    for r in FIRST_REASONS:
        if r in (reasons or []):
            return REASON_LABELS[r]
    return "OVERHEAD"


def _title_for(ac):
    name = ac.get("operator_display") or ac.get("callsign") or "AIRCRAFT"
    return str(name)[:MAX_TITLE]


def _body_line(ac):
    """'CS TYPE · ORIG>DEST (or operator) · alt FT · dist KM · REASON'
    built only from fields the state actually carries."""
    parts = []
    head = " ".join(x for x in [ac.get("callsign"),
                                ac.get("type_code")] if x)
    if head:
        parts.append(head)
    route = ac.get("route") or {}
    o = (route.get("origin") or {}).get("icao")
    d = (route.get("dest") or {}).get("icao")
    if o and d:
        parts.append("%s>%s" % (o, d))
    elif ac.get("operator_display"):
        seg = str(ac["operator_display"])
        if ac.get("operator_role"):
            seg += " (%s)" % ac["operator_role"]
        parts.append(seg)
    if ac.get("altitude_ft") is not None:
        parts.append("%s FT" % format(int(ac["altitude_ft"]), ","))
    if ac.get("dist_km") is not None:
        parts.append("%.1f KM" % ac["dist_km"])
    parts.append(_reason_label(ac.get("cool_reasons")))
    return " · ".join(parts)[:MAX_LINE]


def build_sky_card(state, card_id=DEFAULT_CARD_ID,
                   surfaces=DEFAULT_SURFACES, ttl_s=DEFAULT_TTL_S):
    """The sky card for one poller state, or None when the state
    holds no alerts. Title from the closest alerting aircraft;
    body lists up to four, plus a count line beyond that."""
    alerts = (state or {}).get("alerts") or []
    if not alerts:
        return None
    by_hex = {(a.get("hex") or "").lower(): a
              for a in (state.get("aircraft") or [])}
    chosen = []
    for al in alerts:
        ac = by_hex.get((al.get("hex") or "").lower())
        if ac is None:
            continue
        merged = dict(ac)
        merged["cool_reasons"] = al.get("reasons") or []
        chosen.append(merged)
    if not chosen:
        return None
    chosen.sort(key=lambda a: a.get("dist_km")
                if a.get("dist_km") is not None else 1e9)
    body = [_body_line(a) for a in chosen[:4]]
    if len(chosen) > 4:
        body.append("+ %d MORE OVERHEAD" % (len(chosen) - 4))
    card = {
        "id": card_id,
        "type": "inform",
        "kicker": "OVERHEAD",
        "title": _title_for(chosen[0]),
        "body": body,
        "surfaces": list(surfaces),
        "ttl_s": ttl_s,
        "preempt": False,
    }
    return validate_card(card)


def _default_transport(url, payload, headers):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def post_card(endpoint, card, secret=None, secret_header="x-card-secret",
              transport=None):
    """POST a validated card as JSON to the configured receiver.
    Returns the HTTP status; raises CardError for a card that
    fails the contract, before anything is sent. The secret, when
    the builder's receiver requires one, travels in a header
    named by secret_header and comes from the caller's
    environment, never from config values or this file."""
    validate_card(card)
    headers = {"Content-Type": "application/json"}
    if secret:
        headers[secret_header] = secret
    send = transport or _default_transport
    return send(endpoint, card, headers)


class CardPusher:
    """Stateful pusher for the display loop: re-posts the sky
    card while alerts persist (each post refreshes the ttl),
    throttled to post_interval_s. When the sky goes quiet it
    simply stops; the last card expires at the receiver."""

    def __init__(self, endpoint, secret=None,
                 secret_header="x-card-secret",
                 card_id=DEFAULT_CARD_ID,
                 surfaces=DEFAULT_SURFACES, ttl_s=DEFAULT_TTL_S,
                 post_interval_s=60, transport=None):
        self.endpoint = endpoint
        self.secret = secret
        self.secret_header = secret_header
        self.card_id = card_id
        self.surfaces = surfaces
        self.ttl_s = ttl_s
        self.post_interval_s = post_interval_s
        self.transport = transport
        self._last_post = 0.0

    def update(self, state, now=None):
        """Post if the state holds alerts and the interval has
        passed. Returns the HTTP status, or None when nothing
        was posted."""
        now = time.time() if now is None else now
        card = build_sky_card(state, card_id=self.card_id,
                              surfaces=self.surfaces,
                              ttl_s=self.ttl_s)
        if card is None:
            return None
        if now - self._last_post < self.post_interval_s:
            return None
        status = post_card(self.endpoint, card, secret=self.secret,
                           secret_header=self.secret_header,
                           transport=self.transport)
        self._last_post = now
        return status


def load_card_pusher(cfg):
    """Build the CardPusher the config asks for, or None when
    card push is not configured. Config (display.cards):
    endpoint, surfaces, ttl_s, post_interval_s, secret_env
    (the NAME of the environment variable holding the shared
    secret, per the kit's config rule: names, never values)."""
    ccfg = ((cfg.get("display") or {}).get("cards")) or {}
    endpoint = ccfg.get("endpoint")
    if not endpoint:
        return None
    secret = None
    env_name = ccfg.get("secret_env")
    if env_name:
        secret = os.environ.get(env_name) or None
    return CardPusher(
        endpoint,
        secret=secret,
        card_id=ccfg.get("card_id", DEFAULT_CARD_ID),
        surfaces=ccfg.get("surfaces", DEFAULT_SURFACES),
        ttl_s=ccfg.get("ttl_s", DEFAULT_TTL_S),
        post_interval_s=ccfg.get("post_interval_s", 60))
