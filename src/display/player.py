#!/usr/bin/env python3
"""player.py - the Overhead display player.

One player process drives every surface in the config. For each
surface it renders frames with the render package and pushes
them to the surface's sink (display.sinks), on the cadence the
config asks for. The player owns three decisions:

  View selection. A primary-map surface shows the sky while
  there is traffic in the sector and the rail map when the sky
  is empty (sky priority, the estate's arbitration rule); a
  show request (display.show) overrides both while it lasts.
  Companion surfaces show the departure board, ambient surfaces
  get the reduced text lines, shared surfaces get the sky with
  the renderer's shared-room reduction applied.

  Alerts. When the poller's state carries a new alert, surfaces
  react per their profile: "map" surfaces just push promptly
  (the sky renderer draws the alert band), "card" surfaces show
  the alert card for 20 s, "page" surfaces put the card on the
  sink's alert channel for 45 s and preempt any view, "none"
  surfaces ignore alerts entirely.

  Honesty about failure. A missing basemap, a missing state
  file, or a dead transit service produces a labelled frame
  ("BASEMAP MISSING", "WAITING FOR DATA"), never a stale frame
  presented as live and never a crash. Every surface is ticked
  inside its own try/except: one broken surface cannot stop the
  others.

The player renders at exactly the profile's pixel size. If an
HTTP device reports a different size on /status, the player
logs a warning and keeps rendering at the profile size: a
rotated panel gets its own designed profile (guide ch. 7), it
is never silently rotated or scaled into place.

Run it:
    python3 -m display.player --config config.yaml
    python3 -m display.player --config config.yaml --once
(--once renders and pushes one frame per surface and exits,
for cron-style setups and the smoke test.)
"""
import argparse
import io
import json
import os
import sys
import time
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

# Make `python3 -m display.player` work from a bare checkout as
# well as with src/ on PYTHONPATH.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from common.surface import load_surfaces          # noqa: E402
from .show import read_show_request               # noqa: E402
from .sinks import TextSink, make_sink            # noqa: E402

TICK_S = 1.0            # loop cadence: alert checks feel instant
MCP_TTL_S = 5.0         # board/vehicle refetch at most this often
CARD_HOLD_S = 20        # alert "card" hold time
PAGE_HOLD_S = 45        # alert "page" hold time
BASEMAP_RETRY_S = 60    # retry a missing basemap at most this often

BASEMAP_MISSING_TEXT = "BASEMAP MISSING - run render.basemap"
WAITING_TEXT = "WAITING FOR DATA"


def _log(msg):
    sys.stderr.write("player: %s\n" % msg)
    sys.stderr.flush()


# ------------------------------------------------------------- frames --

def image_to_png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _load_font(size):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow: load_default takes no size
        return ImageFont.load_default()


def _wrap(draw, text, font, max_width):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def fallback_frame(surface, text):
    """A plain labelled frame at exactly the surface's size.

    Used whenever the honest thing to show is a message rather
    than a map: no basemap yet, no data yet, no renderer yet.
    Text is drawn at the surface's font floor (never smaller).
    """
    img = Image.new("RGB", surface.size, (14, 16, 20))
    draw = ImageDraw.Draw(img)
    size = surface.font_floor(max(14, min(44, surface.width // 22)))
    font = _load_font(size)
    lines = _wrap(draw, text, font, surface.width - 32)
    line_h = size + 6
    y = (surface.height - line_h * len(lines)) / 2.0
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text(((surface.width - w) / 2.0, y), line, font=font,
                  fill=(210, 216, 224))
        y += line_h
    return img


def text_frame(surface, lines):
    """Render text lines as a simple image.

    For ambient surfaces whose sink takes images: the matrix
    reduction as plain lines on a dark ground, top anchored,
    clipped at the frame edge rather than shrunk.
    """
    img = Image.new("RGB", surface.size, (10, 10, 12))
    draw = ImageDraw.Draw(img)
    size = surface.font_floor(16)
    font = _load_font(size)
    line_h = size + 6
    y = 8
    for line in lines:
        if y + line_h > surface.height:
            break
        draw.text((10, y), line, font=font, fill=(220, 224, 230))
        y += line_h
    return img


# --------------------------------------------------------------- data --

def normalize_board(result):
    """Normalize a transit_board tool result to the renderers'
    board shape: [{label, departures: [{..., minutes}]}].

    The transit service wraps its stops as {"stops": [...]} and
    stamps each departure with minutes_from_now (computed when
    the tool was called); the renderers read "minutes". Both
    translations happen here, at the seam, so neither side has
    to know the other's spelling.
    """
    if isinstance(result, dict):
        result = result.get("stops") or result.get("board") or []
    board = []
    for stop in result or []:
        if not isinstance(stop, dict):
            continue
        deps = []
        for dep in stop.get("departures") or []:
            dep = dict(dep)
            if dep.get("minutes") is None \
                    and dep.get("minutes_from_now") is not None:
                dep["minutes"] = dep["minutes_from_now"]
            deps.append(dep)
        board.append({"label": stop.get("label") or stop.get("stop_id"),
                      "departures": deps})
    return board


def load_state(data_dir):
    """The poller's state.json, or None when missing/malformed."""
    try:
        with open(os.path.join(data_dir, "state.json")) as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def _alert_epoch(alert):
    """Best-effort epoch seconds for an alert's "at" field."""
    at = alert.get("at")
    if isinstance(at, (int, float)):
        return float(at)
    if isinstance(at, str):
        try:
            return float(at)
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(
                at.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _newest_alert(state):
    alerts = (state or {}).get("alerts") or []
    if not alerts:
        return None
    timed = [(_alert_epoch(a), a) for a in alerts]
    if all(t is None for t, _a in timed):
        return alerts[-1]
    return max(timed, key=lambda p: p[0] if p[0] is not None else -1)[1]


def _data_dir(cfg, cfg_path):
    data_dir = (cfg.get("paths") or {}).get("data_dir", "data")
    if os.path.isabs(data_dir):
        return data_dir
    return os.path.join(os.path.dirname(os.path.abspath(cfg_path)),
                        data_dir)


# ------------------------------------------------------------ runtime --

class SurfaceRuntime:
    """Per-surface player state: sink, basemaps, cadence, alerts."""

    def __init__(self, player, surface):
        self.player = player
        self.surface = surface
        self.sink = make_sink(surface, player.cfg)
        self._basemaps = {}       # kind -> (result_or_None, tried_at)
        self.view = None
        self.next_push = 0.0
        self.hold_until = 0.0
        self.alert_shown_id = None
        self.alert_posted = False
        self.status_checked = False

    def basemap(self, kind, now):
        """(image, projector) for this surface, or None.

        Loaded lazily through render.basemap and cached. A
        missing basemap is retried at most every BASEMAP_RETRY_S
        seconds so building one while the player runs is picked
        up without a restart.
        """
        hit = self._basemaps.get(kind)
        if hit is not None and (hit[0] is not None
                                or now - hit[1] < BASEMAP_RETRY_S):
            return hit[0]
        result = None
        try:
            from render.basemap import load_basemap
            result = load_basemap(self.player.cfg, self.surface, kind)
        except Exception as e:
            _log("surface %s: basemap %s unavailable: %s"
                 % (self.surface.name, kind, e))
        self._basemaps[kind] = (result, now)
        return result


class Player:
    def __init__(self, cfg, cfg_path):
        self.cfg = cfg
        self.data_dir = _data_dir(cfg, cfg_path)
        disp = cfg.get("display") or {}
        self.push_interval = float(disp.get("push_interval_s", 15))
        self.rail_interval = float(disp.get("rail_push_interval_s", 5))
        self.sky_priority = bool(disp.get("sky_priority_over_rail", True))
        self._mcp_cache = {}      # key -> (fetched_at, (result, ok))
        self._geometry = None
        self._geometry_mtime = None
        self.runtimes = []
        for surface in load_surfaces(cfg):
            try:
                self.runtimes.append(SurfaceRuntime(self, surface))
            except Exception as e:
                _log("surface %s: setup failed, surface skipped: %s"
                     % (surface.name, e))

    # -- MCP-backed data ------------------------------------------

    def _mcp_url(self, key):
        svc = (self.cfg.get("services") or {}).get(key) or {}
        host, port = svc.get("host"), svc.get("port")
        if not host or not port:
            return None
        return "http://%s:%s/mcp" % (host, port)

    def _mcp_secret(self):
        name = (self.cfg.get("services") or {}).get("secret_env")
        return os.environ.get(name) if name else None

    def _call_cached(self, key, tool):
        """(result, ok) for one transit tool, TTL-cached.

        Any failure (service down, not configured, bad reply)
        yields ok=False and the caller falls back to an empty
        result: an empty network map or a "no data" board is the
        honest picture of a dead feed.
        """
        now = time.time()
        hit = self._mcp_cache.get(key)
        if hit and now - hit[0] < MCP_TTL_S:
            return hit[1]
        value = (None, False)
        url = self._mcp_url("transit_mcp")
        if url:
            try:
                from common.mcp_base import call_tool
                value = (call_tool(url, self._mcp_secret(), tool), True)
            except Exception as e:
                _log("%s call failed: %s" % (tool, e))
        self._mcp_cache[key] = (now, value)
        return value

    def board(self):
        """(departures board, ok) from the transit service."""
        result, ok = self._call_cached("board", "transit_board")
        if not ok or result is None:
            return [], False
        return normalize_board(result), True

    def vehicles(self):
        """Vehicle list from the transit service ([] on failure)."""
        result, ok = self._call_cached("vehicles", "transit_vehicles")
        if not ok or result is None:
            return []
        if isinstance(result, dict):
            result = result.get("vehicles") or []
        return list(result)

    def geometry(self):
        """Rail geometry from data/rail_geometry.json.

        Reloaded when the file changes (the geometry builder can
        rerun while the player is up). Missing or malformed
        geometry yields an empty network, which the rail
        renderer draws as-is.
        """
        path = os.path.join(self.data_dir, "rail_geometry.json")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return {"routes": {}, "stations": []}
        if self._geometry is None or mtime != self._geometry_mtime:
            try:
                with open(path) as f:
                    self._geometry = json.load(f)
                self._geometry_mtime = mtime
            except (OSError, ValueError) as e:
                _log("rail geometry unreadable: %s" % e)
                return {"routes": {}, "stations": []}
        return self._geometry

    # -- per-surface tick ------------------------------------------

    def tick(self, rt, now, state, show_req):
        s = rt.surface
        if not rt.status_checked:
            rt.status_checked = True
            self._check_device_size(rt)
        if rt.alert_posted and now >= rt.hold_until:
            rt.sink.clear_alert()
            rt.alert_posted = False
        self._handle_alerts(rt, now, state)
        if now < rt.hold_until or now < rt.next_push:
            return
        view = self._choose_view(rt, state, show_req)
        rt.view = view
        self._push_view(rt, now, state, view)
        rt.next_push = now + (self.rail_interval if view == "rail"
                              else self.push_interval)

    def push_once(self, rt, now, state, show_req):
        """--once mode: one normal frame, no alert handling."""
        view = self._choose_view(rt, state, show_req)
        rt.view = view
        self._push_view(rt, now, state, view)

    def _check_device_size(self, rt):
        status = rt.sink.device_status()
        if not status:
            return
        w, h = status.get("width"), status.get("height")
        if w and h and (int(w), int(h)) != rt.surface.size:
            _log("surface %s: device reports %sx%s but the profile "
                 "is %dx%d. Profiles are designed, not auto-rotated: "
                 "rendering continues at the profile size. For the "
                 "panel the other way up, design a second surface "
                 "profile (guide ch. 7)."
                 % (rt.surface.name, w, h,
                    rt.surface.width, rt.surface.height))

    def _handle_alerts(self, rt, now, state):
        s = rt.surface
        if s.alerts == "none" or not state:
            return
        alert = _newest_alert(state)
        if alert is None:
            return
        aid = (alert.get("hex"), alert.get("at"))
        if aid == rt.alert_shown_id:
            return
        rt.alert_shown_id = aid
        if s.alerts == "map":
            # The sky renderer draws the band; just push promptly.
            rt.next_push = now
            return
        try:
            from render.sky_map import render_alert_card
            img = render_alert_card(alert, self.cfg, s)
        except Exception as e:
            _log("surface %s: alert card failed: %s" % (s.name, e))
            return
        png = image_to_png_bytes(img)
        if s.alerts == "page":
            # The alert channel preempts whatever the device is
            # showing; sinks without one fall back to the frame.
            if rt.sink.post_alert(png):
                rt.alert_posted = True
            else:
                rt.sink.push_image(png)
            rt.hold_until = now + PAGE_HOLD_S
        else:  # "card"
            rt.sink.push_image(png)
            rt.hold_until = now + CARD_HOLD_S

    def _choose_view(self, rt, state, show_req):
        s = rt.surface
        targeted = (show_req
                    and show_req.get("surface") in ("all", s.name))
        if s.role == "ambient":
            # A text surface has no views to switch; show requests
            # are not meaningful on it and are ignored.
            return "ambient"
        if s.role == "companion":
            # The board is the companion's one job. A show request
            # for a map view must not blank it, so only a "board"
            # request (its native view anyway) is honoured.
            return "board"
        if targeted:
            return show_req["view"]
        # primary-map and shared surfaces: sky/rail arbitration.
        # No state at all reads as the sky view, which renders
        # the WAITING FOR DATA frame rather than a confident map.
        if state is None:
            return "sky"
        if self.sky_priority and state.get("aircraft"):
            return "sky"
        if self.sky_priority:
            return "rail"     # sky is empty: the trains get the map
        return "rail"

    # -- rendering and pushing --------------------------------------

    def _theme_for(self, state):
        """The frame's theme from display.theme: "day"/"night"
        pin it, "auto" decides per frame from the sun and the
        context block's weather (render/themes.py), and anything
        else (including unset) keeps the shipped dark scheme by
        returning None. A decision failure is never a frame
        failure: it logs and falls back to None."""
        setting = str((self.cfg.get("display") or {}).get("theme")
                      or "").strip().lower()
        if setting in ("day", "night"):
            return setting
        if setting != "auto":
            return None
        try:
            from common.config import home_latlon
            from render.themes import decide_theme
            home = home_latlon(self.cfg)
            theme, why = decide_theme(
                (state or {}).get("context"), lat=home[0], lon=home[1],
                tz_name=(self.cfg.get("home") or {}).get("timezone")
                or "UTC")
            _log("theme: %s [%s]" % (theme, why))
            return theme
        except Exception as e:
            _log("theme decision failed, dark scheme kept: %s" % e)
            return None

    def _themed_basemap(self, rt, img, theme):
        """The surface's basemap graded for a theme, cached per
        (basemap, theme) on the runtime: grading is a bake, not a
        per-frame cost."""
        cache = getattr(rt, "_graded_basemaps", None)
        if cache is None:
            cache = rt._graded_basemaps = {}
        key = (id(img), theme)
        if key not in cache:
            from render.themes import grade_basemap
            cache.clear()
            cache[key] = grade_basemap(img, theme)
        return cache[key]

    def _info_panel(self, state):
        """The info-panel payload for one sky frame, or None.

        Built from flights/blurbs.py: the spotlight entry for the
        rotating cool aircraft and the context lines for the
        fallback. Every failure degrades to None (no panel) rather
        than costing the frame: the panel is annotation over the
        map, never the map itself."""
        try:
            from flights import blurbs, enrich
            if not hasattr(self, "_panel_enricher"):
                self._panel_enricher = enrich.load_enricher(
                    self.cfg, self.data_dir)
            enricher = self._panel_enricher
            registry_lookup = enricher.registry_row if enricher else None
            enr = self.cfg.get("enrichment") or {}
            stories_name = enr.get("stories_file",
                                   "operator_stories.json")
            stories_path = os.path.join(self.data_dir, stories_name) \
                if stories_name else None
            disp = self.cfg.get("display") or {}
            payload = blurbs.build_payload(
                state, registry_lookup=registry_lookup,
                stories_path=stories_path,
                polish_cfg=disp.get("polish"))
            entry = blurbs.spotlight(payload)
            label = (self.cfg.get("airports") or {}).get("home_airport")
            if label and len(label) == 4 and label.startswith("K"):
                label = label[1:]
            logos_dir = disp.get("logos_dir")
            if not logos_dir:
                candidate = os.path.join(self.data_dir, "logos")
                logos_dir = candidate if os.path.isdir(candidate) else None
            return {"entry": entry,
                    "context": blurbs.context_lines(
                        (state or {}).get("context"),
                        airport_label=label),
                    "airport_label": label,
                    "logos_dir": logos_dir}
        except Exception as e:
            _log("info panel build failed, frame ships without it: %s"
                 % e)
            return None

    def _board_message(self, surface, text):
        try:
            from render.board import render_board_message
            return render_board_message(surface, text)
        except Exception:
            return fallback_frame(surface, text)

    def _push_view(self, rt, now, state, view):
        s = rt.surface
        if view == "ambient":
            self._push_ambient(rt, state)
            return
        if view == "sky":
            if state is None:
                img = fallback_frame(s, WAITING_TEXT)
            else:
                bm = rt.basemap("sky", now)
                if bm is None:
                    img = fallback_frame(s, BASEMAP_MISSING_TEXT)
                else:
                    from render.sky_map import render_sky
                    theme = self._theme_for(state)
                    bm_img = bm[0]
                    if theme:
                        bm_img = self._themed_basemap(rt, bm[0], theme)
                    panel = None
                    if s.has_layer("info-panel"):
                        panel = self._info_panel(state)
                    img = render_sky(state, self.cfg, s, bm_img, bm[1],
                                     theme=theme, panel=panel)
            rt.sink.push_image(image_to_png_bytes(img))
            return
        if view == "rail":
            bm = rt.basemap("rail", now)
            if bm is None:
                img = fallback_frame(s, BASEMAP_MISSING_TEXT)
            else:
                from render.train_map import render_rail
                img = render_rail(self.vehicles(), self.geometry(),
                                  self.cfg, s, bm[0], bm[1], now)
            rt.sink.push_image(image_to_png_bytes(img))
            return
        if view == "board":
            board, ok = self.board()
            if board:
                from render.board import render_board
                img = render_board(board, self.cfg, s)
            else:
                img = self._board_message(
                    s, "NO DEPARTURES" if ok else WAITING_TEXT)
            rt.sink.push_image(image_to_png_bytes(img))
            return
        _log("surface %s: unknown view %r" % (s.name, view))

    def _push_ambient(self, rt, state):
        lines = []
        try:
            from render import matrix
            if state is not None:
                lines.extend(matrix.flights_lines(state))
            board, _ok = self.board()
            lines.extend(matrix.trains_lines(board))
        except Exception as e:
            _log("surface %s: matrix lines failed: %s"
                 % (rt.surface.name, e))
        if isinstance(rt.sink, TextSink):
            rt.sink.push_text(lines)
        else:
            if not lines and state is None:
                lines = [WAITING_TEXT]
            img = text_frame(rt.surface, lines)
            rt.sink.push_image(image_to_png_bytes(img))

    # -- main loop ----------------------------------------------------

    def run(self, once=False):
        while True:
            now = time.time()
            state = load_state(self.data_dir)
            show_req = read_show_request(self.data_dir, now)
            for rt in self.runtimes:
                try:
                    if once:
                        self.push_once(rt, now, state, show_req)
                    else:
                        self.tick(rt, now, state, show_req)
                except Exception as e:
                    _log("surface %s failed: %s: %s"
                         % (rt.surface.name, type(e).__name__, e))
            if once:
                return 0
            time.sleep(TICK_S)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Overhead display player: renders frames for "
                    "every surface in the config and pushes them "
                    "to each surface's sink.")
    ap.add_argument("--config", required=True,
                    help="path to config.yaml")
    ap.add_argument("--once", action="store_true",
                    help="push one frame per surface and exit")
    args = ap.parse_args(argv)

    from common.config import load_config
    cfg = load_config(args.config)
    player = Player(cfg, args.config)
    if not player.runtimes:
        _log("no usable surfaces in config; exiting")
        return 1
    return player.run(once=args.once)


if __name__ == "__main__":
    sys.exit(main())
