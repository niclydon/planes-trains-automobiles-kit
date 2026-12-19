#!/usr/bin/env python3
"""layered_server.py - serve the layered sky page for one surface.

The layered counterpart to the kiosk-display module's frame
server: instead of publishing one baked frame, this server
publishes a living page. The basemap loads once; aircraft and
trains move over it as glyphs, interpolated between real fixes
by the page itself (display/layered.html), fed by
display/layered_feed.py shaping the same state the baked
renderers consume.

Routes (everything else is 404):

  /                  the layered page
  /feed.json         one cycle of moving traffic + theme + panel
  /geometry.json     projection, rings, finals, rail geometry
  /basemap-day.png   the surface's basemap, day grade
  /basemap-night.png the surface's basemap, night grade
  /glyphs.json       the glyph library manifest
  /glyphs/<name>-<day|night>.png
                     one glyph variant (name from the manifest)
  /type-icons/<cat>.png
                     the kit's side-profile type icons, for the
                     spotlight panel (render/type_icons.py's set)
  /logos/<CODE>.png  a carrier logo from YOUR logos directory
                     (display.logos_dir), when one exists

The night grade served here is the graded OpenStreetMap ground
(render.themes.grade_basemap over the aligned crop-and-resize
bake in render/basemap.py): the layered page's night ground is
the same ground as its day, graded - one geography, two
treatments, so overlays and ground can never disagree about
where a street is.

Data: the flights poller's state.json and the transit
geometry cache from the data directory, and the transit
service's vehicles/board through the shared MCP client, TTL
cached exactly as the display player caches them. A dead
transit service yields an empty network, never an error: an
empty map is the honest picture of a dead feed.

Run:  python3 -m display.layered_server --config config.yaml \
          [--surface NAME]
Host/port come from services.layered in config (default
127.0.0.1:8079). This is a home-LAN protocol; do not expose it
to the internet.
"""
import argparse
import io
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from common.config import home_latlon, load_config  # noqa: E402
from common.surface import load_surfaces  # noqa: E402
from display import layered_feed  # noqa: E402
from render import basemap as basemap_mod  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
GLYPHS_DIR = os.path.join(HERE, "..", "render", "glyphs")
TYPE_ICONS_DIR = os.path.join(HERE, "..", "render", "type-icons")
PAGE_PATH = os.path.join(HERE, "layered.html")
MCP_TTL_S = 5.0
PANEL_TTL_S = 20.0
_GLYPH_RE = re.compile(r"^/glyphs/([a-z0-9-]+)-(day|night)\.png$")
_ICON_RE = re.compile(r"^/type-icons/([a-z0-9-]+)\.png$")
_LOGO_RE = re.compile(r"^/logos/([A-Z0-9]{2,4})\.png$")


def _log(msg):
    print("layered_server: %s" % msg, file=sys.stderr, flush=True)


class LayeredService:
    def __init__(self, cfg, surface):
        self.cfg = cfg
        self.surface = surface
        self.data_dir = basemap_mod.data_dir(cfg)
        self.state_path = os.path.join(self.data_dir, "state.json")
        self.geometry_path = os.path.join(self.data_dir,
                                          "rail_geometry.json")
        self._mcp_cache = {}
        self._graded = {}
        self._panel_cache = (0.0, None, None)
        self._ledger_cache = None  # ((stamp, date), summary)
        self._basemap_img = None
        self._basemap_meta = None
        self._rail_geometry = None
        self._rail_mtime = None
        self.logos_dir = self._logos_dir()

    # -- data ---------------------------------------------------

    def _logos_dir(self):
        disp = self.cfg.get("display") or {}
        logos_dir = disp.get("logos_dir")
        if not logos_dir:
            candidate = os.path.join(self.data_dir, "logos")
            logos_dir = candidate if os.path.isdir(candidate) else None
        return logos_dir

    def read_state(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except Exception:
            return {}

    def rail_geometry(self):
        try:
            mtime = os.path.getmtime(self.geometry_path)
        except OSError:
            return {}
        if self._rail_geometry is None or mtime != self._rail_mtime:
            try:
                with open(self.geometry_path) as f:
                    self._rail_geometry = json.load(f)
                self._rail_mtime = mtime
            except Exception:
                return self._rail_geometry or {}
        return self._rail_geometry

    def _mcp_url(self):
        svc = (self.cfg.get("services") or {}).get("transit_mcp") or {}
        host, port = svc.get("host"), svc.get("port")
        if not host or not port:
            return None
        return "http://%s:%s/mcp" % (host, port)

    def _call_cached(self, key, tool):
        now = time.time()
        hit = self._mcp_cache.get(key)
        if hit and now - hit[0] < MCP_TTL_S:
            return hit[1]
        value = None
        url = self._mcp_url()
        if url:
            try:
                from common.mcp_base import call_tool
                name = (self.cfg.get("services") or {}).get("secret_env")
                secret = os.environ.get(name) if name else None
                value = call_tool(url, secret, tool)
            except Exception as e:
                _log("%s call failed: %s" % (tool, e))
        self._mcp_cache[key] = (now, value)
        return value

    def vehicles(self):
        result = self._call_cached("vehicles", "transit_vehicles")
        if isinstance(result, dict):
            return result.get("vehicles") or []
        return []

    def board(self):
        return self._call_cached("board", "transit_board") or {}

    # -- basemap / theme -----------------------------------------

    def basemap(self):
        """(PIL image, Projector) for the surface's sky basemap,
        built on first use through render/basemap.py's cache."""
        if self._basemap_img is None:
            png_path, meta = basemap_mod.build_basemap(
                self.cfg, self.surface, "sky")
            from PIL import Image
            from common.geo import Projector
            self._basemap_img = Image.open(png_path).convert("RGB")
            self._basemap_meta = meta
            self._projector = Projector(meta)
        return self._basemap_img, self._projector

    def graded_png(self, theme_name):
        if theme_name not in self._graded:
            from render.themes import grade_basemap
            img, _proj = self.basemap()
            graded = grade_basemap(img, theme_name)
            buf = io.BytesIO()
            graded.save(buf, format="PNG")
            self._graded[theme_name] = buf.getvalue()
        return self._graded[theme_name]

    def theme_for(self, state):
        """(name, why): display.theme pins or auto-decides,
        mirroring the display player's rule; anything else keeps
        the shipped dark scheme."""
        setting = str((self.cfg.get("display") or {}).get("theme")
                      or "").strip().lower()
        if setting in ("day", "night"):
            return setting, "config display.theme=%s" % setting
        if setting != "auto":
            return "night", "default dark scheme"
        try:
            from render.themes import decide_theme
            home = home_latlon(self.cfg)
            return decide_theme(
                (state or {}).get("context"), lat=home[0], lon=home[1],
                tz_name=(self.cfg.get("home") or {}).get("timezone")
                or "UTC")
        except Exception as e:
            _log("theme decision failed, dark scheme kept: %s" % e)
            return "night", "decision failed, dark scheme kept"

    # -- pass ledger ----------------------------------------------

    def _ledger_path(self):
        fam = ((self.cfg.get("alerts") or {}).get("familiarity")
               or {})
        return os.path.join(
            self.data_dir, fam.get("ledger_file") or "passes.jsonl")

    def _home_tz(self):
        return (self.cfg.get("home") or {}).get("timezone") or "UTC"

    def ledger_summary(self):
        """Today's pass-ledger summary (flights/pass_analysis),
        memoized on the ledger file's (size, mtime) stamp and
        the local date: a feed build re-reads nothing when the
        ledger has not grown, and pass_ledger.load_passes is
        itself incremental when it has. None when the analysis
        is unavailable."""
        now = time.time()
        try:
            from flights import pass_analysis
            stamp = None
            try:
                st = os.stat(self._ledger_path())
                stamp = (st.st_size, st.st_mtime_ns)
            except OSError:
                stamp = None
            date_local = pass_analysis.day_bounds(
                now, self._home_tz())[2]
            key = (stamp, date_local)
            if self._ledger_cache and self._ledger_cache[0] == key:
                return self._ledger_cache[1]
            summary = pass_analysis.day_summary(
                now, path=self._ledger_path(),
                tz_name=self._home_tz())
            self._ledger_cache = (key, summary)
            return summary
        except Exception:
            return None

    # -- panel ----------------------------------------------------

    def panel(self, state):
        """The feed's panel object, TTL cached: the blurbs
        spotlight when a cool aircraft is up, else the context
        lines - the player's _info_panel, shaped for the page."""
        now = time.time()
        stamp, _key, cached = self._panel_cache
        try:
            key = os.path.getmtime(self.state_path)
        except OSError:
            key = 0.0
        if cached is not None and now - stamp < PANEL_TTL_S \
                and key == _key:
            return cached
        panel = None
        try:
            from flights import blurbs, enrich
            if not hasattr(self, "_enricher"):
                self._enricher = enrich.load_enricher(
                    self.cfg, self.data_dir)
            enricher = self._enricher
            registry_lookup = enricher.registry_row if enricher \
                else None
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
            icon_url = logo_url = None
            if entry is not None:
                d = entry.get("dossier") or {}
                ac = next((a for a in state.get("aircraft") or []
                           if (a.get("hex") or "").lower()
                           == (d.get("hex") or "")), None)
                if ac is not None:
                    row = layered_feed.aircraft_row(ac, self.cfg)
                    if row["glyph_cat"]:
                        icon_url = "/type-icons/%s.png" % row["glyph_cat"]
                    cs = (ac.get("callsign") or "")[:3].upper()
                    if self.logos_dir and cs and os.path.exists(
                            os.path.join(self.logos_dir, cs + ".png")):
                        logo_url = "/logos/%s.png" % cs
            regulars = None
            if entry is None:
                regulars = layered_feed.regulars_panel(
                    self.ledger_summary(), self._home_tz())
            panel = layered_feed.format_panel(
                entry, blurbs.context_lines(
                    (state or {}).get("context"), airport_label=label),
                label, icon_url=icon_url, logo_url=logo_url,
                regulars=regulars)
        except Exception as e:
            _log("panel build failed, feed ships without it: %s" % e)
            panel = None
        self._panel_cache = (now, key, panel)
        return panel

    # -- documents --------------------------------------------------

    def geometry_doc(self):
        _img, projector = self.basemap()
        return layered_feed.build_geometry(
            self.cfg, self.surface, projector, self.rail_geometry())

    def scanner_alerts_doc(self):
        """The producer's alert file, validated: the document
        /scanner-alerts.json serves verbatim when it parses,
        and a valid empty state when it does not (missing,
        torn, or wrong-shaped producer output must never break
        the display)."""
        empty = {"updated": time.time(), "alerts": []}
        try:
            from scanner import config as scanner_config
            path = scanner_config.alerts_out_path(self.cfg)
            with open(path) as f:
                doc = json.load(f)
            if not isinstance(doc, dict) \
                    or not isinstance(doc.get("alerts"), list):
                return empty
            return doc
        except Exception:
            return empty

    def scanner_alerts(self):
        """Live high-severity cards for the feed: the overlay
        shows severity == "high" only, and a card whose expiry
        has passed is already gone from the display even if
        the producer has not rewritten the file yet."""
        now = time.time()
        out = []
        for a in self.scanner_alerts_doc().get("alerts") or []:
            if not isinstance(a, dict):
                continue
            if a.get("severity") != "high":
                continue
            try:
                if float(a.get("expires") or 0) <= now:
                    continue
            except (TypeError, ValueError):
                continue
            out.append(a)
        return out
    def first_train(self, vehicles):
        """Run the First Train state machine over this cycle's
        vehicles (display/first_train.py). The layered server
        owns the state file in the data directory; the card is
        a feed field, so the page draws exactly what fired.
        Disabled by display.first_train.enabled: false. Any
        failure returns None: the card never breaks the feed."""
        try:
            ft_cfg = (self.cfg.get("display") or {}).get(
                "first_train") or {}
            if not ft_cfg.get("enabled", True):
                return None
            if not hasattr(self, "_ft_tracker"):
                from display.first_train import FirstTrainTracker
                state_path = os.path.join(
                    self.data_dir,
                    ft_cfg.get("state_file") or "first_train.json")
                self._ft_tracker = FirstTrainTracker(
                    state_path, home_latlon(self.cfg),
                    tz_name=(self.cfg.get("home") or {}).get(
                        "timezone") or "UTC",
                    min_zero_s=ft_cfg.get("min_zero_s", 90 * 60),
                    show_s=ft_cfg.get("show_s", 30 * 60),
                    log_fn=_log)
            return self._ft_tracker.update(vehicles)
        except Exception as e:
            _log("first train failed, feed ships without it: %s" % e)
            return None

    def feed_doc(self):
        state = self.read_state()
        _img, projector = self.basemap()
        theme_name, why = self.theme_for(state)
        from render.themes import themed_palette
        palette = layered_feed.page_palette(
            themed_palette(self.surface, theme_name))
        vehicles = self.vehicles()
        return layered_feed.build_feed(
            self.cfg, self.surface, state, vehicles,
            self.board(), self.rail_geometry(), projector,
            theme_name, why, palette,
            "/basemap-%s.png" % theme_name, layered_feed.OSM_CREDIT,
            self.panel(state),
            scanner_alerts=self.scanner_alerts(),
            first_train=self.first_train(vehicles),
            ledger=self.ledger_summary())


def make_handler(svc):
    with open(PAGE_PATH, "rb") as f:
        page = f.read()
    try:
        with open(os.path.join(GLYPHS_DIR, "glyphs.json"), "rb") as f:
            manifest = f.read()
    except OSError:
        manifest = b"{}"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            try:
                if path == "/" or path == "/layered":
                    self._send(200, "text/html; charset=utf-8", page)
                elif path == "/feed.json":
                    self._json(svc.feed_doc())
                elif path == "/scanner-alerts.json":
                    self._json(svc.scanner_alerts_doc())
                elif path == "/geometry.json":
                    self._json(svc.geometry_doc())
                elif path in ("/basemap-day.png", "/basemap-night.png"):
                    theme = path.split("-")[1].split(".")[0]
                    self._send(200, "image/png", svc.graded_png(theme))
                elif path == "/glyphs.json":
                    self._send(200, "application/json", manifest)
                elif _GLYPH_RE.match(path):
                    self._file(os.path.join(GLYPHS_DIR,
                                            path[len("/glyphs/"):]))
                elif _ICON_RE.match(path):
                    self._file(os.path.join(TYPE_ICONS_DIR,
                                            path[len("/type-icons/"):]))
                elif _LOGO_RE.match(path):
                    if not svc.logos_dir:
                        self._send(404, "text/plain", b"not found\n")
                    else:
                        self._file(os.path.join(
                            svc.logos_dir, path[len("/logos/"):]))
                else:
                    self._send(404, "text/plain", b"not found\n")
            except FileNotFoundError:
                self._send(503, "text/plain",
                           b"basemap not built yet\n")
            except Exception as e:
                _log("GET %s failed: %s" % (path, e))
                self._send(500, "text/plain", b"error\n")

        def _file(self, fs_path):
            try:
                with open(fs_path, "rb") as f:
                    data = f.read()
            except OSError:
                self._send(404, "text/plain", b"not found\n")
                return
            self._send(200, "image/png", data)

        def _json(self, doc):
            self._send(200, "application/json",
                       json.dumps(doc).encode("utf-8"))

        def _send(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config",
                        default=os.environ.get("OVERHEAD_CONFIG",
                                               "config.yaml"))
    parser.add_argument("--surface", default=None,
                        help="surface name; default: the primary-map "
                             "surface, else the first")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    surfaces = load_surfaces(cfg)
    surface = None
    for s in surfaces:
        if args.surface and s.name == args.surface:
            surface = s
        elif not args.surface and getattr(s, "role", None) \
                == "primary-map" and surface is None:
            surface = s
    surface = surface or surfaces[0]
    svc = LayeredService(cfg, surface)
    svc_cfg = (cfg.get("services") or {}).get("layered") or {}
    host = svc_cfg.get("host", "127.0.0.1")
    port = int(svc_cfg.get("port", 8079))
    server = ThreadingHTTPServer((host, port), make_handler(svc))
    _log("serving the layered page for surface %s on %s:%d"
         % (surface.name, host, port))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
